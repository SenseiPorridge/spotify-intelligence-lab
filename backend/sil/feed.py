"""Insights feed: automatic findings about your listening, each backed by exact numbers.

Every finding comes from a fixed rule over the plays table (no AI, no estimates): a set of finders
each look for one kind of story (a surge, a new obsession, a comeback, a record, a streak...), keep it
only when it clears a threshold that makes it worth reading, and give it an interest score. The feed
is the findings sorted by score, one per artist or song, so the same name doesn't fill the page.

The feed is computed "as of" a date: only plays before that date count, and "recent" means relative
to it. By default that is the end of the data, so the feed follows new imports.

Definitions match the rest of the app: a play is a stream of 30 seconds or more, hours sum every
stream, days are local calendar days, a streak is consecutive days with at least one stream, and an
artist is "new" on their first-ever stream.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict

from .db import Database
from .engine import MIN_PLAY_MS, data_bounds

MAX_ITEMS = 24
RECENT_MONTHS = 6          # "new obsession", "comeback" and "went quiet" look at this many months back
RECORD_WINDOW_DAYS = 365   # a record counts as news if it was set this recently
SEASONS = {12: "winter", 3: "spring", 6: "summer", 9: "autumn"}
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
PLAY_MILESTONES = [1_000, 2_500, 5_000, 10_000, 25_000, 50_000, 100_000, 250_000, 500_000]
ARTIST_MILESTONES = [500, 1_000, 2_000, 3_000, 5_000, 10_000]

HOW = {
    "surge": "Plays (streams of 30 s or more) of the artist in the latest complete season, against the season before. "
             "Seasons are Dec–Feb, Mar–May, Jun–Aug and Sep–Nov. Shown when plays at least doubled and rose by 15 or more.",
    "new_obsession": f"Artists whose first-ever stream in your whole history is in the last {RECENT_MONTHS} months, "
                     "ranked by plays since that first stream. Shown from 25 plays.",
    "comeback": "An artist you played again after a year or more without a single play, with the return in the "
                f"last {RECENT_MONTHS} months. Needs 30+ plays before the gap and 10+ since.",
    "went_quiet": f"A top-15 artist of the 12 months before the last {RECENT_MONTHS} complete months whose play rate "
                  "fell by 80% or more since.",
    "streak": "Consecutive local calendar days with at least one music stream. The current streak counts only if "
              "it reaches the last day of your data, and is shown when it is 14+ days and in your top 10.",
    "artist_streak": "Consecutive local calendar days with at least one stream of the same artist.",
    "on_repeat": "Plays of one song in the latest complete month, ranked against every song in every month of your history.",
    "record": "Hours of music (every stream, however short) per calendar month, ISO week (Monday start) or day. "
              f"Shown when the all-time record was set in the last {RECORD_WINDOW_DAYS} days.",
    "season_change": "Hours of music in the latest complete season against the same season a year before. "
                     "Shown when the change is 15% or more.",
    "genre_shift": f"Share of your plays by artists with each genre among their top MusicBrainz genres, last {RECENT_MONTHS} "
                   "complete months against the 12 months before. An artist with three genres counts for each.",
    "milestone": "The date of your Nth play (streams of 30 s or more), counted in time order, in the last 90 days.",
}


# --------------------------------------------------------------------------- dates

def add_months(d: dt.date, n: int) -> dt.date:
    m = d.year * 12 + (d.month - 1) + n
    return dt.date(m // 12, m % 12 + 1, 1)


def month_label(d: dt.date) -> str:
    return f"{MON[d.month - 1]} {d.year}"


def day_label(d: dt.date) -> str:
    return f"{d.day} {MON[d.month - 1]} {d.year}"


def season_of(start: dt.date) -> str:
    name = SEASONS[start.month]
    if start.month == 12:
        return f"winter {start.year}–{str(start.year + 1)[2:]}"
    return f"{name} {start.year}"


def latest_season(as_of: dt.date) -> tuple[dt.date, dt.date]:
    """The last complete Dec–Feb / Mar–May / Jun–Aug / Sep–Nov season before as_of (exclusive end)."""
    end = dt.date(as_of.year, as_of.month, 1)
    while end.month not in (3, 6, 9, 12):
        end = add_months(end, -1)
    return add_months(end, -3), end


def _span_text(a: dt.date, b: dt.date) -> str:
    """Months a..b (b exclusive), e.g. 'Sep–Nov 2026'."""
    last = add_months(b, -1)
    if a.year == last.year:
        return f"{MON[a.month - 1]}–{MON[last.month - 1]} {a.year}"
    return f"{month_label(a)} – {month_label(last)}"


def _gap_text(days: int) -> str:
    years, rest = divmod(days, 365)
    months = rest // 30
    parts = []
    if years:
        parts.append(f"{years} year{'s' if years > 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months > 1 else ''}")
    return " and ".join(parts) or f"{days} days"


def _times(r: float) -> str:
    return f"{r:.1f}×" if r < 10 else f"{r:.0f}×"


def _n(x: float) -> str:
    return f"{x:,.0f}"


def _dtm(d: dt.date) -> dt.datetime:
    return dt.datetime.combine(d, dt.time())


# --------------------------------------------------------------------------- item building

def _item(kind: str, subject: tuple, score: float, title: str, text: str, when: dt.date, *,
          facts: list[tuple[str, object]], links: list[dict], spec: dict | None = None,
          ask: str | None = None, spark: dict | None = None) -> dict:
    return {
        "id": f"{kind}:" + "/".join(str(s) for s in subject),
        "kind": kind, "subject": list(subject), "score": round(min(score, 100.0), 1),
        "title": title, "text": text, "date": when,
        "facts": [{"label": k, "value": v} for k, v in facts],
        "links": links, "chart_spec": spec, "ask": ask, "spark": spark, "how": HOW[kind],
    }


def _artist_link(a: str) -> dict:
    return {"to": "artist", "label": f"{a} page", "name": a}


def _monthly_spec(measure: str, a: dt.date, b: dt.date, artists: list[str] | None = None,
                  tracks: list[str] | None = None, genres: list[str] | None = None) -> dict:
    return {"measure": measure, "time_grain": "month", "date_from": a, "date_to": b,
            "artists": artists or [], "tracks": tracks or [], "genres": genres or []}


def _monthly_ask(prefix: str, a: dt.date, b: dt.date) -> str:
    last = add_months(b, -1)
    return f"{prefix} per month from {MON[a.month - 1]} {a.year} to {MON[last.month - 1]} {last.year}"


def _spark(series: dict[dt.date, float], a: dt.date, b: dt.date, unit: str,
           highlight: tuple[dt.date, dt.date] | None = None) -> dict:
    pts, m = [], a
    while m < b:
        pts.append({"label": month_label(m), "value": series.get(m, 0),
                    "hi": bool(highlight and highlight[0] <= m < highlight[1])})
        m = add_months(m, 1)
    return {"unit": unit, "grain": "month", "points": pts}


# --------------------------------------------------------------------------- the feed

class Context:
    """Shared, once-per-feed aggregates. Everything is music only and before as_of."""

    def __init__(self, db: Database, as_of: dt.date, first_day: dt.date):
        self.db, self.as_of, self.first_day = db, as_of, first_day
        self.month0 = dt.date(as_of.year, as_of.month, 1)            # start of the current (maybe partial) month
        self.last_month = (add_months(self.month0, -1), self.month0)  # latest complete month
        self.recent_from = add_months(self.month0, -RECENT_MONTHS)
        self.where = "media = 'music' AND ts_local < ?"
        self.params = [_dtm(as_of)]
        rows = db.query(f"""
            SELECT artist, CAST(date_trunc('month', ts_local) AS DATE) AS m,
                   count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays, sum(ms_played) AS ms
            FROM plays WHERE {self.where} AND artist IS NOT NULL GROUP BY 1, 2""", self.params)
        self.artist_month: dict[str, dict[dt.date, int]] = defaultdict(dict)
        for r in rows:
            self.artist_month[r["artist"]][r["m"]] = r["plays"]

    def artist_plays(self, artist: str, a: dt.date, b: dt.date) -> int:
        return sum(v for m, v in self.artist_month.get(artist, {}).items() if a <= m < b)

    def plays_between(self, a: dt.date, b: dt.date) -> dict[str, int]:
        out: dict[str, int] = {}
        for artist, ms in self.artist_month.items():
            n = sum(v for m, v in ms.items() if a <= m < b)
            if n:
                out[artist] = n
        return out


def feed(db: Database, as_of: dt.date | None = None, limit: int = MAX_ITEMS) -> dict:
    lo, hi = data_bounds(db)
    if lo is None:
        return {"empty": True, "items": []}
    as_of = min(as_of or hi, hi)
    if as_of <= lo:
        return {"empty": False, "as_of": as_of - dt.timedelta(days=1), "first_day": lo,
                "last_day": hi - dt.timedelta(days=1), "items": [], "considered": 0}
    ctx = Context(db, as_of, lo)
    found: list[dict] = []
    for finder in FINDERS:
        found.extend(finder(ctx))
    return {"empty": False, "as_of": as_of - dt.timedelta(days=1), "first_day": lo,
            "last_day": hi - dt.timedelta(days=1), "items": rank(found, limit), "considered": len(found)}


KIND_PENALTY = 6.0   # each earlier pick of the same kind lowers the next one's place, so one kind can't fill the feed
MAX_PER_KIND = 6


def rank(found: list[dict], limit: int = MAX_ITEMS) -> list[dict]:
    """Most interesting first, one finding per artist or song, kinds mixed.

    Greedy: repeatedly take the finding with the best score after a penalty for how many of its kind
    are already in. The penalty only orders the feed; each finding keeps its own score.
    """
    best: dict[tuple, dict] = {}
    for f in sorted(found, key=lambda x: (-x["score"], x["id"])):
        best.setdefault(tuple(f["subject"]), f)
    pool = list(best.values())
    picked: list[dict] = []
    per_kind: dict[str, int] = defaultdict(int)
    while pool and len(picked) < limit:
        f = min(pool, key=lambda x: (-(x["score"] - KIND_PENALTY * per_kind[x["kind"]]), x["id"]))
        pool.remove(f)
        if per_kind[f["kind"]] >= MAX_PER_KIND:
            continue
        per_kind[f["kind"]] += 1
        picked.append(f)
    return picked


# --------------------------------------------------------------------------- finders

def surges(ctx: Context) -> list[dict]:
    a, b = latest_season(ctx.as_of)
    pa = add_months(a, -3)
    if pa < dt.date(ctx.first_day.year, ctx.first_day.month, 1):
        return []
    cur, prev = ctx.plays_between(a, b), ctx.plays_between(pa, a)
    out = []
    for artist, n in cur.items():
        p = prev.get(artist, 0)
        if p == 0 or n < 25 or n - p < 15 or n < 2 * p:
            continue  # p == 0 is a discovery or a comeback: their own finders tell that story
        ratio = n / p
        score = 35 + 6 * math.log2(min(ratio, 8.0)) + min(25.0, (n - p) / 4)
        season, before = season_of(a), season_of(pa)
        spark_from = add_months(b, -12)
        out.append(_item(
            "surge", ("artist", artist), score,
            f"{artist}: {_times(ratio)} the plays in {season}",
            f"You played {artist} {n:,} times in {season} ({_span_text(a, b)}), {_times(ratio)} the {p:,} "
            f"in {before}.", add_months(b, -1),
            facts=[(f"Plays, {season}", n), (f"Plays, {before}", p), ("Ratio", round(ratio, 2))],
            links=[_artist_link(artist)],
            spec=_monthly_spec("plays", spark_from, b, artists=[artist]),
            ask=_monthly_ask(f"{artist} plays", spark_from, b),
            spark=_spark(ctx.artist_month[artist], spark_from, b, "plays", (a, b))))
    return out


def new_obsessions(ctx: Context) -> list[dict]:
    if ctx.recent_from < add_months(ctx.first_day, 12):
        return []  # under a year of history before the window: too much would look new
    firsts = ctx.db.query(f"""
        SELECT artist, min(ts_local) AS first_ts FROM plays WHERE {ctx.where} AND artist IS NOT NULL
        GROUP BY 1 HAVING min(ts_local) >= ?""", ctx.params + [_dtm(ctx.recent_from)])
    if not firsts:
        return []
    since_all = ctx.plays_between(ctx.recent_from, ctx.as_of + dt.timedelta(days=31))
    ranking = sorted(since_all.values(), reverse=True)
    out = []
    for r in firsts:
        artist, first = r["artist"], r["first_ts"]
        n = mine = since_all.get(artist, 0)  # every play is after the first stream, which is in the window
        if n < 25:
            continue
        rank = 1 + sum(1 for v in ranking if v > mine)
        score = 45 + min(30.0, n / 10) + (10 if rank <= 5 else 0)
        m0 = dt.date(first.year, first.month, 1)
        end = add_months(ctx.as_of - dt.timedelta(days=1), 1)
        tail = f", your #{rank} artist since {day_label(ctx.recent_from)}" if rank <= 20 else ""
        out.append(_item(
            "new_obsession", ("artist", artist), score,
            f"New obsession: {artist}",
            f"You first played {artist} on {day_label(first.date())} and have played them {n:,} times since{tail}.",
            first.date(),
            facts=[("First stream", first.date()), ("Plays since", n),
                   (f"Rank since {day_label(ctx.recent_from)}", rank)],
            links=[_artist_link(artist)],
            spec=_monthly_spec("plays", m0, end, artists=[artist]),
            ask=_monthly_ask(f"{artist} plays", m0, end),
            spark=_spark(ctx.artist_month[artist], m0, end, "plays")))
    return out


def comebacks(ctx: Context) -> list[dict]:
    rows = ctx.db.query(f"""
        WITH p AS (SELECT artist, ts_local, lag(ts_local) OVER (PARTITION BY artist ORDER BY ts_local) AS prev
                   FROM plays WHERE {ctx.where} AND artist IS NOT NULL AND ms_played >= {MIN_PLAY_MS})
        SELECT artist, ts_local AS back, prev AS before,
               CAST(ts_local AS DATE) - CAST(prev AS DATE) AS gap
        FROM p WHERE ts_local >= ? AND prev IS NOT NULL AND CAST(ts_local AS DATE) - CAST(prev AS DATE) >= 365
        ORDER BY gap DESC""", ctx.params + [_dtm(ctx.recent_from)])
    out, done = [], set()
    for r in rows:
        artist = r["artist"]
        if artist in done:
            continue
        done.add(artist)
        cnt = ctx.db.query(f"""
            SELECT count(*) FILTER (WHERE ts_local < ?) AS before, count(*) FILTER (WHERE ts_local >= ?) AS since
            FROM plays WHERE {ctx.where} AND artist = ? AND ms_played >= {MIN_PLAY_MS}""",
                           [r["back"], r["back"]] + ctx.params + [artist])[0]
        if cnt["before"] < 30 or cnt["since"] < 10:
            continue
        gap = int(r["gap"])
        score = 42 + min(15.0, gap / 120) + min(15.0, cnt["since"] / 5) + min(10.0, cnt["before"] / 50)
        end = add_months(ctx.as_of - dt.timedelta(days=1), 1)
        start = max(add_months(end, -36), dt.date(ctx.first_day.year, ctx.first_day.month, 1))
        back = r["back"].date()
        out.append(_item(
            "comeback", ("artist", artist), score,
            f"{artist} is back",
            f"After {_gap_text(gap)} without a single play, {artist} returned on {day_label(back)}: "
            f"{cnt['since']:,} plays since. Before the break you had played them {cnt['before']:,} times, "
            f"last on {day_label(r['before'].date())}.", back,
            facts=[("Days away", gap), ("Last play before", r["before"].date()), ("Back on", back),
                   ("Plays before", cnt["before"]), ("Plays since", cnt["since"])],
            links=[_artist_link(artist)],
            spec=_monthly_spec("plays", start, end, artists=[artist]),
            ask=_monthly_ask(f"{artist} plays", start, end),
            spark=_spark(ctx.artist_month[artist], start, end, "plays", (dt.date(back.year, back.month, 1), end))))
    return out


def went_quiet(ctx: Context) -> list[dict]:
    b = ctx.month0
    a = add_months(b, -RECENT_MONTHS)
    pa = add_months(a, -12)
    if pa < dt.date(ctx.first_day.year, ctx.first_day.month, 1):
        return []
    prev, cur = ctx.plays_between(pa, a), ctx.plays_between(a, b)
    top = sorted(prev.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
    out = []
    for rank, (artist, p) in enumerate(top, 1):
        n = cur.get(artist, 0)
        rate_before, rate_now = p / 12, n / RECENT_MONTHS
        if p < 80 or rate_now > 0.2 * rate_before:
            continue
        score = 30 + min(20.0, p / 30) + (5 if n == 0 else 0)
        out.append(_item(
            "went_quiet", ("artist", artist), score,
            f"{artist} has gone quiet",
            f"{artist} was your #{rank} artist in the 12 months to {month_label(add_months(a, -1))} with {p:,} plays "
            f"({rate_before:.1f} a month). In the {RECENT_MONTHS} months since: {n:,} "
            f"({rate_now:.1f} a month).", add_months(b, -1),
            facts=[(f"Plays, {_span_text(pa, a)}", p), (f"Plays, {_span_text(a, b)}", n), ("Rank before", rank)],
            links=[_artist_link(artist)],
            spec=_monthly_spec("plays", pa, b, artists=[artist]),
            ask=_monthly_ask(f"{artist} plays", pa, b),
            spark=_spark(ctx.artist_month[artist], pa, b, "plays", (a, b))))
    return out


def _recency_score(end: dt.date, as_of: dt.date, base: float) -> float:
    age = (as_of - end).days
    return base + (20 if age <= 7 else 15 if age <= 90 else 8 if age <= RECORD_WINDOW_DAYS else -15)


def streaks(ctx: Context) -> list[dict]:
    days = [r["d"] for r in ctx.db.query(
        f"SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays WHERE {ctx.where} ORDER BY 1", ctx.params)]
    runs: list[tuple[dt.date, dt.date, int]] = []
    for d in days:
        if runs and (d - runs[-1][1]).days == 1:
            runs[-1] = (runs[-1][0], d, runs[-1][2] + 1)
        else:
            runs.append((d, d, 1))
    if not runs:
        return []
    last_day = ctx.as_of - dt.timedelta(days=1)
    best = max(runs, key=lambda r: (r[2], -r[0].toordinal()))
    ranked = sorted(runs, key=lambda r: (-r[2], r[0]))
    out = []
    a, b, n = best
    current = runs[-1] if runs[-1][1] == last_day else None
    if current is best:
        title, text = (f"You're on your longest-ever streak: {n} days",
                       f"You've played music every day since {day_label(a)}: {n} days in a row, your longest ever.")
    else:
        title, text = (f"Longest-ever streak: {n} days",
                       f"Your longest run of days in a row with music was {n} days, {day_label(a)} to {day_label(b)}. "
                       f"It ended on {day_label(b)}.")
    runner = ranked[1] if len(ranked) > 1 else None
    facts = [("Days", n), ("From", a), ("To", b)]
    if runner:
        facts.append(("Next longest", runner[2]))
    if n >= 7:
        out.append(_item("streak", ("streak", "longest"), _recency_score(b, ctx.as_of, 35), title, text, b,
                         facts=facts, links=[{"to": "habits", "label": "Habits"}],
                         spec={"measure": "hours", "time_grain": "day", "date_from": a, "date_to": b + dt.timedelta(days=1)},
                         ask=f"hours per day from {day_label(a)} to {day_label(b)}"))
    rank = 1 + sum(1 for r in runs if current and r[2] > current[2])
    if current and current is not best and current[2] >= 14 and rank <= 10:  # a top-10 run is worth a card
        a, b, n = current
        out.append(_item("streak", ("streak", "current"), 45 + min(15.0, n / 5),
                         f"{n}-day streak and counting",
                         f"You've played music every day since {day_label(a)}: {n} days, your #{rank} streak ever "
                         f"(record: {best[2]}).", b,
                         facts=[("Days", n), ("Since", a), ("All-time rank", rank), ("Record", best[2])],
                         links=[{"to": "habits", "label": "Habits"}]))
    return out


def artist_streaks(ctx: Context) -> list[dict]:
    rows = ctx.db.query(f"""
        WITH d AS (SELECT DISTINCT artist, CAST(ts_local AS DATE) AS d FROM plays WHERE {ctx.where} AND artist IS NOT NULL),
        g AS (SELECT artist, d, d - CAST(row_number() OVER (PARTITION BY artist ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT artist, min(d) AS a, max(d) AS b, count(*) AS n FROM g GROUP BY artist, grp HAVING count(*) >= 5
        ORDER BY n DESC, b DESC, artist""", ctx.params)
    if not rows:
        return []
    out = []
    best = rows[0]
    picks = [(best, 1)]
    recent = [r for r in rows if (ctx.as_of - r["b"]).days <= 90 and r["n"] >= 7]
    if recent and recent[0] is not best:
        r = recent[0]
        picks.append((r, 1 + sum(1 for x in rows if x["n"] > r["n"])))
    for r, rank in picks:
        artist = r["artist"]
        ever = "your longest run with any artist" if rank == 1 else f"#{rank} among all your runs with one artist"
        out.append(_item(
            "artist_streak", ("artist", artist), _recency_score(r["b"], ctx.as_of, 30 if rank == 1 else 25),
            f"{r['n']} days in a row of {artist}",
            f"You played {artist} every day from {day_label(r['a'])} to {day_label(r['b'])}: {r['n']} days, {ever}.",
            r["b"], facts=[("Days", r["n"]), ("From", r["a"]), ("To", r["b"]), ("Rank", rank)],
            links=[_artist_link(artist)],
            spec={"measure": "plays", "time_grain": "day", "date_from": r["a"], "date_to": r["b"] + dt.timedelta(days=1),
                  "artists": [artist]},
            ask=f"{artist} plays per day from {day_label(r['a'])} to {day_label(r['b'])}"))
    return out


def on_repeat(ctx: Context) -> list[dict]:
    a, b = ctx.last_month
    rows = ctx.db.query(f"""
        WITH tm AS (SELECT track, artist, CAST(date_trunc('month', ts_local) AS DATE) AS m, count(*) AS n
                    FROM plays WHERE {ctx.where} AND track IS NOT NULL AND ms_played >= {MIN_PLAY_MS} GROUP BY ALL)
        , r AS (SELECT *, rank() OVER (ORDER BY n DESC) AS rank, count(*) OVER () AS total FROM tm)
        SELECT track, artist, n, rank, total FROM r WHERE m = ? ORDER BY n DESC, track LIMIT 1""", ctx.params + [a])
    if not rows or rows[0]["n"] < 12:
        return []
    r = rows[0]
    rank, n = int(r["rank"]), int(r["n"])
    if rank > 50:
        return []
    score = 40 + (25 if rank == 1 else 15 if rank <= 5 else 5 if rank <= 20 else 0) + min(10.0, n / 5)
    where = "more than any song in any other month" if rank == 1 else f"#{rank} of {int(r['total']):,} song-months in your history"
    months = ctx.db.query(f"""
        SELECT CAST(date_trunc('month', ts_local) AS DATE) AS m, count(*) AS n FROM plays
        WHERE {ctx.where} AND track = ? AND artist = ? AND ms_played >= {MIN_PLAY_MS} GROUP BY 1""",
                          ctx.params + [r["track"], r["artist"]])
    start = add_months(b, -12)
    return [_item(
        "on_repeat", ("track", r["artist"], r["track"]), score,
        f"On repeat: “{r['track']}”",
        f"You played “{r['track']}” by {r['artist']} {n} times in {month_label(a)}, {where}.", a,
        facts=[(f"Plays, {month_label(a)}", n), ("Rank among song-months", rank)],
        links=[{"to": "track", "label": "Song page", "artist": r["artist"], "track": r["track"]},
               {"to": "periodrecap", "label": f"{month_label(a)} recap", "kind": "month", "key": f"{a:%Y-%m}"}],
        spec=_monthly_spec("plays", start, b, tracks=[f"{r['track']} — {r['artist']}"]),
        ask=_monthly_ask(f"plays of {r['track']} by {r['artist']}", start, b),
        spark=_spark({x["m"]: x["n"] for x in months}, start, b, "plays", (a, b)))]


def records(ctx: Context) -> list[dict]:
    out = []
    grains = [("month", "Biggest month ever", 55), ("week", "Biggest week ever", 48), ("day", "Biggest day ever", 42)]
    for grain, title, base in grains:
        rows = ctx.db.query(f"""
            SELECT CAST(date_trunc('{grain}', ts_local) AS DATE) AS p, sum(ms_played) / 3600000.0 AS h
            FROM plays WHERE {ctx.where} GROUP BY 1 ORDER BY 1""", ctx.params)
        if grain != "day":  # only complete periods can hold a record
            span = {"month": lambda d: add_months(d, 1), "week": lambda d: d + dt.timedelta(days=7)}[grain]
            rows = [r for r in rows if span(r["p"]) <= ctx.as_of and r["p"] >= ctx.first_day]
        if len(rows) < 2:
            continue
        best = max(rows, key=lambda r: (r["h"], -r["p"].toordinal()))
        if (ctx.as_of - best["p"]).days > RECORD_WINDOW_DAYS:
            continue
        before = [r for r in rows if r["p"] < best["p"]]
        if not before:
            continue
        prev = max(before, key=lambda r: (r["h"], -r["p"].toordinal()))
        pct = 100 * (best["h"] / prev["h"] - 1) if prev["h"] else 0
        p = best["p"]
        name = {"month": month_label(p), "week": f"the week of {day_label(p)}", "day": day_label(p)}[grain]
        prev_name = {"month": month_label(prev["p"]), "week": f"the week of {day_label(prev['p'])}",
                     "day": day_label(prev["p"])}[grain]
        links: list[dict] = []
        if grain == "month":
            links.append({"to": "periodrecap", "label": f"{month_label(p)} recap", "kind": "month", "key": f"{p:%Y-%m}"})
        elif grain == "week":
            iso = p.isocalendar()
            links.append({"to": "periodrecap", "label": "Week recap", "kind": "week", "key": f"{iso[0]}-W{iso[1]:02d}"})
        else:
            links.append({"to": "history", "label": "History"})
        if grain == "day":
            s, e = dt.date(p.year, p.month, 1), add_months(p, 1)
            spec = {"measure": "hours", "time_grain": "day", "date_from": s, "date_to": e}
            ask = f"hours per day in {MON[p.month - 1]} {p.year}"
        elif grain == "month":
            s = add_months(p, -11)
            spec, ask = _monthly_spec("hours", s, add_months(p, 1)), _monthly_ask("hours", s, add_months(p, 1))
        elif grain == "week":
            s = p - dt.timedelta(weeks=25)
            spec = {"measure": "hours", "time_grain": "week", "date_from": s, "date_to": p + dt.timedelta(days=7)}
            ask = f"hours per week from {day_label(s)} to {day_label(p + dt.timedelta(days=6))}"
        out.append(_item(
            "record", ("record", grain), base + min(10.0, pct / 3), title,
            f"{name[0].upper() + name[1:]} was your biggest {grain} of music ever: {best['h']:.1f} hours, "
            f"{pct:.0f}% above the previous record ({prev_name}, {prev['h']:.1f} hours).", p,
            facts=[("Hours", round(best["h"], 2)), ("Previous record hours", round(prev["h"], 2)),
                   ("Previous record set", prev["p"])], links=links, spec=spec, ask=ask))
    return out


def season_change(ctx: Context) -> list[dict]:
    a, b = latest_season(ctx.as_of)
    pa, pb = add_months(a, -12), add_months(b, -12)
    if pa < dt.date(ctx.first_day.year, ctx.first_day.month, 1):
        return []
    rows = ctx.db.query(f"""
        SELECT CAST(date_trunc('month', ts_local) AS DATE) AS m, sum(ms_played) / 3600000.0 AS h
        FROM plays WHERE {ctx.where} AND ts_local >= ? GROUP BY 1""", ctx.params + [_dtm(pa)])
    by = {r["m"]: r["h"] for r in rows}
    cur = sum(v for m, v in by.items() if a <= m < b)
    prev = sum(v for m, v in by.items() if pa <= m < pb)
    if cur < 10 or prev < 10:
        return []
    pct = 100 * (cur / prev - 1)
    if abs(pct) < 15:
        return []
    more = "more" if pct > 0 else "less"
    return [_item(
        "season_change", ("season", f"{a:%Y-%m}"), 30 + min(25.0, abs(pct) / 4),
        f"{abs(pct):.0f}% {more} music in {season_of(a)}",
        f"You listened to {cur:.1f} hours of music in {season_of(a)}, {abs(pct):.0f}% {more} than the "
        f"{prev:.1f} hours in {season_of(pa)}.", add_months(b, -1),
        facts=[(f"Hours, {season_of(a)}", round(cur, 2)), (f"Hours, {season_of(pa)}", round(prev, 2)),
               ("Change", f"{pct:+.1f}%")],
        links=[{"to": "recap", "label": f"{add_months(b, -1).year} recap", "year": add_months(b, -1).year}],
        spec=_monthly_spec("hours", pa, b), ask=_monthly_ask("hours", pa, b),
        spark=_spark(by, pa, b, "hours", (a, b)))]


def genre_shifts(ctx: Context) -> list[dict]:
    if not ctx.db.scalar("SELECT count(*) FROM artist_genres"):
        return []
    b = ctx.month0
    a = add_months(b, -RECENT_MONTHS)
    pa = add_months(a, -12)
    if pa < dt.date(ctx.first_day.year, ctx.first_day.month, 1):
        return []
    tot = ctx.db.query(f"""
        SELECT count(*) FILTER (WHERE ts_local >= ?) AS cur, count(*) FILTER (WHERE ts_local < ?) AS prev
        FROM plays WHERE media = 'music' AND ms_played >= {MIN_PLAY_MS} AND ts_local >= ? AND ts_local < ?""",
                       [_dtm(a), _dtm(a), _dtm(pa), _dtm(b)])[0]
    if not tot["cur"] or not tot["prev"]:
        return []
    rows = ctx.db.query(f"""
        SELECT genre, count(*) FILTER (WHERE ts_local >= ?) AS cur, count(*) FILTER (WHERE ts_local < ?) AS prev
        FROM plays_g WHERE media = 'music' AND ms_played >= {MIN_PLAY_MS} AND ts_local >= ? AND ts_local < ?
        GROUP BY 1""", [_dtm(a), _dtm(a), _dtm(pa), _dtm(b)])
    out = []
    for r in rows:
        s_now, s_before = 100 * r["cur"] / tot["cur"], 100 * r["prev"] / tot["prev"]
        pts = s_now - s_before
        if abs(pts) < 5 or (r["cur"] < 20 and r["prev"] < 20):
            continue
        up = pts > 0
        g = r["genre"]
        out.append(_item(
            "genre_shift", ("genre", g), 35 + min(25.0, abs(pts) * 1.5),
            f"{g[0].upper() + g[1:]} {'is rising' if up else 'is fading'}",
            f"{g[0].upper() + g[1:]} artists made up {s_now:.1f}% of your plays in {_span_text(a, b)}, "
            f"{'up' if up else 'down'} from {s_before:.1f}% in {_span_text(pa, a)} ({r['cur']:,} plays against {r['prev']:,}).",
            add_months(b, -1),
            facts=[(f"Share, {_span_text(a, b)}", f"{s_now:.1f}%"), (f"Share, {_span_text(pa, a)}", f"{s_before:.1f}%"),
                   (f"Plays, {_span_text(a, b)}", r["cur"]), (f"Plays, {_span_text(pa, a)}", r["prev"])],
            links=[{"to": "ask", "label": "Top genres", "q": f"top genres from {month_label(a)} to {month_label(add_months(b, -1))}"}],
            spec=_monthly_spec("plays", pa, b, genres=[g]), ask=_monthly_ask(f"{g} plays", pa, b)))
    out.sort(key=lambda x: -x["score"])
    return out[:2]


def milestones(ctx: Context) -> list[dict]:
    since = ctx.as_of - dt.timedelta(days=90)
    out = []
    marks = ",".join(str(m) for m in PLAY_MILESTONES)
    rows = ctx.db.query(f"""
        WITH n AS (SELECT ts_local, row_number() OVER (ORDER BY ts_local, ts_end, track_uri) AS k
                   FROM plays WHERE {ctx.where} AND ms_played >= {MIN_PLAY_MS})
        SELECT k, ts_local FROM n WHERE k IN ({marks}) AND ts_local >= ? ORDER BY k DESC LIMIT 1""",
                        ctx.params + [_dtm(since)])
    for r in rows:
        k = int(r["k"])
        out.append(_item(
            "milestone", ("milestone", "plays"), 30 + 5 * PLAY_MILESTONES.index(k) / 2,
            f"{_n(k)} plays", f"You reached {_n(k)} plays of music on {day_label(r['ts_local'].date())}.",
            r["ts_local"].date(), facts=[("Play number", k), ("Date", r["ts_local"].date())],
            links=[{"to": "history", "label": "History"}]))
    marks = ",".join(str(m) for m in ARTIST_MILESTONES)
    rows = ctx.db.query(f"""
        WITH n AS (SELECT artist, ts_local,
                          row_number() OVER (PARTITION BY artist ORDER BY ts_local, ts_end, track_uri) AS k,
                          min(ts_local) OVER (PARTITION BY artist) AS first_ts
                   FROM plays WHERE {ctx.where} AND artist IS NOT NULL AND ms_played >= {MIN_PLAY_MS})
        SELECT artist, k, ts_local, first_ts FROM n WHERE k IN ({marks}) AND ts_local >= ?
        ORDER BY k DESC, ts_local, artist""", ctx.params + [_dtm(since)])
    done = set()
    for r in rows:
        if r["artist"] in done:
            continue
        done.add(r["artist"])
        k = int(r["k"])
        out.append(_item(
            "milestone", ("artist", r["artist"]), 28 + min(20.0, k / 250),
            f"{_n(k)} plays of {r['artist']}",
            f"You reached {_n(k)} plays of {r['artist']} on {day_label(r['ts_local'].date())}, "
            f"{_gap_text((r['ts_local'] - r['first_ts']).days)} after your first on {day_label(r['first_ts'].date())}.",
            r["ts_local"].date(), facts=[("Play number", k), ("Date", r["ts_local"].date()),
                                         ("First play", r["first_ts"].date())],
            links=[_artist_link(r["artist"])]))
    return out


FINDERS = [surges, new_obsessions, comebacks, went_quiet, streaks, artist_streaks, on_repeat, records,
           season_change, genre_shifts, milestones]


# --------------------------------------------------------------------------- Ask links

SPEC_KEYS = ("measure", "time_grain", "date_from", "date_to", "artists", "tracks", "genres")


def same_question(spec: dict, parsed) -> bool:
    """True when the parsed Ask question asks exactly what the finding's chart shows."""
    got = parsed.model_dump()
    for k in SPEC_KEYS:
        want = spec.get(k, [] if k in ("artists", "tracks", "genres") else None)
        have = got.get(k)
        if isinstance(want, list):
            if sorted(x.lower() for x in want) != sorted(x.lower() for x in have or []):
                return False
        elif want != have:
            return False
    return True


def check_asks(items: list[dict], index, bounds) -> list[dict]:
    """Keep an "Open in Ask" question only if the Ask box reads it back as the same chart.

    Names with words the parser treats specially (a year, "top", "by") could be misread; those
    findings still link to their chart directly, just not through a typed question.
    """
    from . import grammar
    for it in items:
        if not it.get("ask") or not it.get("chart_spec"):
            it["ask"] = None
            continue
        try:
            res = grammar.parse(it["ask"], index, bounds, None)
            ok = res.spec is not None and not res.unknown and same_question(it["chart_spec"], res.spec)
        except Exception:  # noqa: BLE001 (a parser hiccup only costs the shortcut)
            ok = False
        if not ok:
            it["ask"] = None
    return items
