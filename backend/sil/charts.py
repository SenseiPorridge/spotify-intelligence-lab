"""Top charts, year recap, activity calendar, listening habits, discovery and play history.

The gap-closing views against stats.fm, Last.fm and Wrapped. Everything is a direct SQL
calculation over the plays table; nothing here estimates or invents a figure.
"""

from __future__ import annotations

import datetime as dt

from .db import Database
from .engine import MIN_PLAY_MS, data_bounds

PLAY = f"count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS})"
SESSION_GAP_MINUTES = 30

# Spotify records raw device strings ("Android OS 11 API 30 (samsung, SM-G991B)", "Windows 10 (10.0.19044; x64)").
# Group them into families so the breakdown is readable.
PLATFORM_FAMILY = """CASE
    WHEN platform IS NULL THEN 'Unknown'
    WHEN lower(platform) LIKE 'web_player%' OR lower(platform) LIKE '%webplayer%' THEN 'Web player'
    WHEN lower(platform) LIKE '%android%' THEN 'Android'
    WHEN lower(platform) LIKE '%ios%' OR lower(platform) LIKE '%iphone%' OR lower(platform) LIKE '%ipad%' THEN 'iPhone / iPad'
    WHEN lower(platform) LIKE '%windows%' THEN 'Windows'
    WHEN lower(platform) LIKE '%osx%' OR lower(platform) LIKE '%os x%' OR lower(platform) LIKE '%macos%' OR lower(platform) LIKE '%mac %' THEN 'Mac'
    WHEN lower(platform) LIKE '%linux%' THEN 'Linux'
    WHEN lower(platform) LIKE 'partner%' OR lower(platform) LIKE '%speaker%' OR lower(platform) LIKE '%cast%' OR lower(platform) LIKE '%tv%' THEN 'Speakers, TV and other devices'
    ELSE 'Other' END"""

KINDS = {
    # key expression, display-name expression, extra columns for click-through
    "artist": ("artist", "artist"),
    "track": ("track || ' — ' || coalesce(artist, '?')", "track || ' — ' || coalesce(artist, '?')"),
    "album": ("album || ' — ' || coalesce(artist, '?')", "album || ' — ' || coalesce(artist, '?')"),
}


class BadRequest(ValueError):
    pass


def _span(db: Database, date_from: dt.date | None, date_to: dt.date | None) -> tuple[dt.date, dt.date]:
    lo, hi = data_bounds(db)
    if lo is None:
        raise BadRequest("No listening history has been imported yet.")
    a, b = date_from or lo, date_to or hi
    if a >= b:
        raise BadRequest("The start date must be before the end date.")
    return a, b


def _dtm(d: dt.date) -> dt.datetime:
    return dt.datetime.combine(d, dt.time())


# --------------------------------------------------------------------------- top charts

def top_chart(db: Database, kind: str = "artist", date_from: dt.date | None = None, date_to: dt.date | None = None,
              sort: str = "plays", limit: int = 100, compare: bool = True) -> dict:
    """Ranked list for a period, with each row's rank in the equally long period before it."""
    if kind not in KINDS:
        raise BadRequest("kind must be artist, track or album")
    if sort not in {"plays", "hours"}:
        raise BadRequest("sort must be plays or hours")
    limit = max(1, min(int(limit), 500))
    start, end = _span(db, date_from, date_to)
    lo, _ = data_bounds(db)
    key, label = KINDS[kind]
    order = "plays DESC, hours DESC, k" if sort == "plays" else "hours DESC, plays DESC, k"

    def ranked(a: dt.date, b: dt.date) -> list[dict]:
        return db.query(f"""
            SELECT {key} AS k, any_value({label}) AS name, any_value(artist) AS artist, any_value(track) AS track,
                   {PLAY} AS plays, sum(ms_played) / 3600000.0 AS hours, min(ts_local) AS first_ts_in_period,
                   rank() OVER (ORDER BY {PLAY if sort == 'plays' else 'sum(ms_played)'} DESC) AS rnk
            FROM plays WHERE media = 'music' AND {key} IS NOT NULL AND ts_local >= ? AND ts_local < ?
            GROUP BY 1 ORDER BY {order}""", [_dtm(a), _dtm(b)])

    now = ranked(start, end)
    total = len(now)
    prev_rank: dict = {}
    prev_span = None
    if compare and date_from and start > lo:
        length = end - start
        pa = max(start - length, lo)
        if pa < start:
            prev_span = (pa, start)
            prev_rank = {r["k"]: r["rnk"] for r in ranked(pa, start)}
    first_ever = {}
    if now:
        keys = [r["k"] for r in now[:limit]]
        for r in db.query(f"""SELECT {key} AS k, CAST(min(ts_local) AS DATE) AS d FROM plays
                              WHERE media = 'music' AND list_contains(?, {key}) GROUP BY 1""", [keys]):
            first_ever[r["k"]] = r["d"]
    rows = []
    for r in now[:limit]:
        pr = prev_rank.get(r["k"])
        rows.append({
            "rank": r["rnk"], "name": r["name"], "artist": r["artist"], "track": r["track"],
            "plays": r["plays"], "hours": r["hours"],
            "prev_rank": pr, "change": (pr - r["rnk"]) if pr else None,
            "is_new": bool(prev_span) and pr is None,
            "first_heard": first_ever.get(r["k"]),
        })
    return {"kind": kind, "sort": sort, "range": {"from": start, "to": end - dt.timedelta(days=1)},
            "previous": {"from": prev_span[0], "to": prev_span[1] - dt.timedelta(days=1)} if prev_span else None,
            "total_items": total, "rows": rows,
            "definitions": {"change": "Places gained (+) or lost (-) against the equally long period just before. "
                                      "'New' means not played at all in that earlier period.",
                            "ties": "Equal values share a rank; ties in the list are ordered by the other measure, then name."}}


# --------------------------------------------------------------------------- recap

def recap(db: Database, year: int) -> dict:
    a, b = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    lo, hi = data_bounds(db)
    if lo is None or b <= lo or a >= hi:
        raise BadRequest(f"You have no listening history in {year}.")
    p = [_dtm(a), _dtm(b)]
    w = "media = 'music' AND ts_local >= ? AND ts_local < ?"
    head = db.query(f"""
        SELECT sum(ms_played) / 3600000.0 AS hours, sum(ms_played) / 60000.0 AS minutes, {PLAY} AS plays,
               count(DISTINCT artist) AS artists, count(DISTINCT track || ' — ' || coalesce(artist, '')) AS tracks,
               count(DISTINCT album || ' — ' || coalesce(artist, '')) AS albums,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days,
               100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate,
               100.0 * avg(CASE WHEN shuffle THEN 1 ELSE 0 END) AS shuffle_pct
        FROM plays WHERE {w}""", p)[0]
    prev = db.query("SELECT sum(ms_played) / 3600000.0 AS hours FROM plays WHERE media = 'music' "
                    "AND ts_local >= ? AND ts_local < ?", [_dtm(dt.date(year - 1, 1, 1)), _dtm(a)])[0]["hours"]
    head["prev_year_hours"] = prev
    head["covers_full_year"] = lo <= a and hi >= b

    def top(key: str, extra: str = "") -> list[dict]:
        return db.query(f"""
            SELECT {key} AS name, any_value(artist) AS artist, any_value(track) AS track, {PLAY} AS plays,
                   sum(ms_played) / 3600000.0 AS hours
            FROM plays WHERE {w} AND {key} IS NOT NULL GROUP BY 1 ORDER BY plays DESC, hours DESC, name LIMIT 5""", p)

    # Artist sprint: rank of the year's top 5 artists, month by month (by hours that month).
    top5 = [r["name"] for r in db.query(f"""
        SELECT artist AS name FROM plays WHERE {w} AND artist IS NOT NULL GROUP BY 1
        ORDER BY sum(ms_played) DESC, 1 LIMIT 5""", p)]
    sprint = db.query(f"""
        WITH m AS (SELECT CAST(month(ts_local) AS INTEGER) AS m, artist, sum(ms_played) / 3600000.0 AS hours
                   FROM plays WHERE {w} AND artist IS NOT NULL GROUP BY 1, 2),
        r AS (SELECT *, rank() OVER (PARTITION BY m ORDER BY hours DESC) AS rnk FROM m)
        SELECT m, artist, hours, rnk FROM r WHERE list_contains(?, artist) ORDER BY m, rnk""", p + [top5])
    months = db.query(f"""
        WITH m AS (SELECT CAST(month(ts_local) AS INTEGER) AS m, artist, sum(ms_played) AS ms
                   FROM plays WHERE {w} AND artist IS NOT NULL GROUP BY 1, 2),
        r AS (SELECT *, row_number() OVER (PARTITION BY m ORDER BY ms DESC, artist) AS rn,
                       sum(ms) OVER (PARTITION BY m) AS total FROM m)
        SELECT m, artist AS top_artist, ms / 3600000.0 AS top_artist_hours, total / 3600000.0 AS hours
        FROM r WHERE rn = 1 ORDER BY m""", p)

    new_artists = db.query(f"""
        WITH f AS (SELECT artist, min(ts_local) AS first_ts FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1)
        SELECT f.artist, sum(p.ms_played) / 3600000.0 AS hours, {PLAY} AS plays, any_value(f.first_ts) AS first_ts
        FROM f JOIN plays p USING (artist)
        WHERE f.first_ts >= ? AND f.first_ts < ? AND p.media = 'music' AND p.ts_local >= ? AND p.ts_local < ?
        GROUP BY 1 ORDER BY hours DESC, 1""", p + p)
    new_count = len(new_artists)
    if lo >= a:  # data starts inside the year: everything looks new, so don't claim discoveries
        new_artists, new_count = [], None

    day = db.query(f"""SELECT CAST(ts_local AS DATE) AS day, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays
                       FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC, day LIMIT 1""", p)
    month = db.query(f"""SELECT CAST(date_trunc('month', ts_local) AS DATE) AS month, sum(ms_played) / 3600000.0 AS hours
                         FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC, month LIMIT 1""", p)
    wd = db.query(f"""SELECT CAST(isodow(ts_local) AS INTEGER) AS d, sum(ms_played) / 3600000.0 AS hours
                      FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC LIMIT 1""", p)
    hr = db.query(f"""SELECT CAST(hour(ts_local) AS INTEGER) AS h, sum(ms_played) / 3600000.0 AS hours
                      FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC LIMIT 1""", p)
    rep = db.query(f"""SELECT CAST(ts_local AS DATE) AS day, track, artist, {PLAY} AS n FROM plays
                       WHERE {w} AND track IS NOT NULL GROUP BY ALL ORDER BY n DESC, day LIMIT 1""", p)
    streak = db.query(f"""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays WHERE {w}),
        g AS (SELECT d, d - CAST(row_number() OVER (ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT min(d) AS start, max(d) AS "end", count(*) AS days FROM g GROUP BY grp ORDER BY days DESC, start LIMIT 1""", p)
    podcast = db.scalar("SELECT sum(ms_played) / 3600000.0 FROM plays WHERE media = 'podcast' "
                        "AND ts_local >= ? AND ts_local < ?", p)
    top_artist_share = None
    if head["hours"]:
        t = db.query(f"SELECT sum(ms_played) / 3600000.0 AS h FROM plays WHERE {w} AND artist = ?", p + [top5[0]]) if top5 else []
        top_artist_share = 100.0 * t[0]["h"] / head["hours"] if t else None
    return {
        "year": year, "headline": head,
        "top_artists": top("artist"), "top_tracks": top("track || ' — ' || coalesce(artist, '?')"),
        "top_albums": top("album || ' — ' || coalesce(artist, '?')"),
        "sprint": {"artists": top5, "rows": sprint}, "months": months,
        "new_artists": {"count": new_count, "top": new_artists[:5]},
        "busiest_day": day[0] if day else None, "biggest_month": month[0] if month else None,
        "favourite_weekday": wd[0] if wd else None, "favourite_hour": hr[0] if hr else None,
        "most_replayed_day": rep[0] if rep and rep[0]["n"] >= 3 else None,
        "longest_streak": streak[0] if streak else None,
        "podcast_hours": podcast, "top_artist_share": top_artist_share,
        "years_available": [r["y"] for r in db.query(
            "SELECT DISTINCT CAST(year(ts_local) AS INTEGER) AS y FROM plays WHERE media = 'music' ORDER BY 1 DESC")],
        "definitions": {"top": "Top five by plays (30 s or more), ties by hours then name.",
                        "sprint": "Rank among all artists that month by hours; the year's top five by hours.",
                        "new": "Artists whose first-ever play in your whole history falls in this year.",
                        "comparison": "Hours versus the previous calendar year."},
    }


# --------------------------------------------------------------------------- activity calendar

def activity(db: Database, year: int) -> dict:
    a, b = dt.date(year, 1, 1), dt.date(year + 1, 1, 1)
    days = db.query(f"""SELECT CAST(ts_local AS DATE) AS day, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays
                        FROM plays WHERE media = 'music' AND ts_local >= ? AND ts_local < ? GROUP BY 1 ORDER BY 1""",
                    [_dtm(a), _dtm(b)])
    return {"year": year, "days": days,
            "years_available": [r["y"] for r in db.query(
                "SELECT DISTINCT CAST(year(ts_local) AS INTEGER) AS y FROM plays WHERE media = 'music' ORDER BY 1 DESC")]}


# --------------------------------------------------------------------------- habits

def habits(db: Database, date_from: dt.date | None = None, date_to: dt.date | None = None) -> dict:
    start, end = _span(db, date_from, date_to)
    p = [_dtm(start), _dtm(end)]
    w = "media = 'music' AND ts_local >= ? AND ts_local < ?"
    last_day = db.scalar(f"SELECT CAST(max(ts_local) AS DATE) FROM plays WHERE {w}", p)
    runs = db.query(f"""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays WHERE {w}),
        g AS (SELECT d, d - CAST(row_number() OVER (ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT min(d) AS start, max(d) AS "end", CAST(count(*) AS INTEGER) AS days FROM g GROUP BY grp ORDER BY "end" DESC""", p)
    longest = max(runs, key=lambda r: (r["days"], -r["start"].toordinal())) if runs else None
    current = runs[0] if runs and runs[0]["end"] == last_day else None
    sessions = db.query(f"""
        WITH s AS (SELECT ts_start, ts_end, ms_played, ts_local,
                          lag(ts_end) OVER (ORDER BY ts_start, ts_end) AS prev_end
                   FROM plays WHERE {w}),
        n AS (SELECT *, sum(CASE WHEN prev_end IS NULL OR ts_start - prev_end > INTERVAL '{SESSION_GAP_MINUTES} minutes'
                                 THEN 1 ELSE 0 END) OVER (ORDER BY ts_start, ts_end) AS sid FROM s),
        g AS (SELECT sid, min(ts_start) AS a, max(ts_end) AS b, count(*) AS streams, sum(ms_played) AS ms,
                     min(ts_local) AS local_start FROM n GROUP BY sid)
        SELECT count(*) AS sessions, avg(epoch(b - a)) / 60.0 AS avg_minutes, max(epoch(b - a)) / 60.0 AS longest_minutes,
               avg(streams) AS avg_streams, max(streams) AS most_streams
        FROM g""", p)[0]
    longest_session = db.query(f"""
        WITH s AS (SELECT ts_start, ts_end, ts_local, lag(ts_end) OVER (ORDER BY ts_start, ts_end) AS prev_end
                   FROM plays WHERE {w}),
        n AS (SELECT *, sum(CASE WHEN prev_end IS NULL OR ts_start - prev_end > INTERVAL '{SESSION_GAP_MINUTES} minutes'
                                 THEN 1 ELSE 0 END) OVER (ORDER BY ts_start, ts_end) AS sid FROM s)
        SELECT min(ts_local) AS start, epoch(max(ts_end) - min(ts_start)) / 60.0 AS minutes, count(*) AS streams
        FROM n GROUP BY sid ORDER BY minutes DESC, start LIMIT 1""", p)
    platforms = db.query(f"""SELECT {PLATFORM_FAMILY} AS platform, sum(ms_played) / 3600000.0 AS hours,
                              {PLAY} AS plays FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC LIMIT 8""", p)
    mode = db.query(f"""SELECT 100.0 * avg(CASE WHEN shuffle THEN 1 ELSE 0 END) AS shuffle_pct,
                        100.0 * avg(CASE WHEN offline THEN 1 ELSE 0 END) AS offline_pct,
                        100.0 * avg(CASE WHEN reason_end = 'trackdone' THEN 1 ELSE 0 END) AS finished_pct,
                        100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_pct FROM plays WHERE {w}""", p)[0]
    return {
        "range": {"from": start, "to": end - dt.timedelta(days=1)},
        "streaks": {"current": current, "longest": longest, "as_of": last_day},
        "sessions": {**sessions, "longest": longest_session[0] if longest_session else None,
                     "gap_minutes": SESSION_GAP_MINUTES},
        "platforms": platforms, "modes": mode,
        "definitions": {
            "platform": "Spotify's raw device names grouped into families (all Android models together, all Windows versions together).",
            "streak": "Consecutive local calendar days with at least one music stream. The current streak counts "
                      "only if it reaches the last day of your data.",
            "session": f"Streams joined into one session while each starts within {SESSION_GAP_MINUTES} minutes of the "
                       "previous one ending. A session's length runs from first start to last end.",
            "finished": "Streams Spotify ended with 'trackdone'.",
        },
    }


# --------------------------------------------------------------------------- discovery

def discovery(db: Database, date_from: dt.date | None = None, date_to: dt.date | None = None,
              dormant_days: int = 180) -> dict:
    start, end = _span(db, date_from, date_to)
    p = [_dtm(start), _dtm(end)]
    new_by_month = db.query("""
        WITH f AS (SELECT artist, min(ts_local) AS first_ts FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1)
        SELECT CAST(date_trunc('month', first_ts) AS DATE) AS month, CAST(count(*) AS INTEGER) AS artists
        FROM f WHERE first_ts >= ? AND first_ts < ? GROUP BY 1 ORDER BY 1""", p)
    new_tracks = db.query("""
        WITH f AS (SELECT track || ' — ' || artist AS k, min(ts_local) AS first_ts FROM plays
                   WHERE media = 'music' AND track IS NOT NULL AND artist IS NOT NULL GROUP BY 1)
        SELECT CAST(date_trunc('month', first_ts) AS DATE) AS month, CAST(count(*) AS INTEGER) AS tracks
        FROM f WHERE first_ts >= ? AND first_ts < ? GROUP BY 1 ORDER BY 1""", p)
    lo, hi = data_bounds(db)
    cutoff = _dtm(hi - dt.timedelta(days=dormant_days))
    dormant = db.query(f"""
        SELECT artist AS name, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays,
               CAST(max(ts_local) AS DATE) AS last_played
        FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1
        HAVING max(ts_local) < ? ORDER BY hours DESC, 1 LIMIT 15""", [cutoff])
    return {"range": {"from": start, "to": end - dt.timedelta(days=1)}, "new_artists_by_month": new_by_month,
            "new_tracks_by_month": new_tracks, "dormant_days": dormant_days, "dormant": dormant,
            "definitions": {"new": "A first-ever play anywhere in your history, counted in the month it happened. "
                                   "The first month of your data is not meaningful, as everything is new then.",
                            "dormant": f"Your most-listened artists with no play in the last {dormant_days} days of your data."}}


# --------------------------------------------------------------------------- history

def history(db: Database, q: str = "", date_from: dt.date | None = None, date_to: dt.date | None = None,
            limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    w = ["media = 'music'"]
    p: list = []
    if date_from:
        w.append("ts_local >= ?")
        p.append(_dtm(date_from))
    if date_to:
        w.append("ts_local < ?")
        p.append(_dtm(date_to))
    if q.strip():
        w.append("(contains(lower(track), ?) OR contains(lower(artist), ?) OR contains(lower(album), ?))")
        p += [q.strip().lower()] * 3
    where = " AND ".join(w)
    total = db.scalar(f"SELECT count(*) FROM plays WHERE {where}", p)
    rows = db.query(f"""SELECT ts_local, track, artist, album, ms_played, skipped, platform, shuffle, reason_end
                        FROM plays WHERE {where} ORDER BY ts_local DESC, ts_end DESC, track LIMIT ? OFFSET ?""",
                    p + [limit, offset])
    return {"total": total, "offset": offset, "limit": limit, "rows": rows}


# --------------------------------------------------------------------------- album page

def album_page(db: Database, artist: str, album: str) -> dict:
    from .pages import NotFound, _streak
    found = db.query("""SELECT artist, album FROM plays WHERE lower(artist) = lower(?) AND lower(album) = lower(?)
                        GROUP BY ALL ORDER BY sum(ms_played) DESC LIMIT 1""", [artist, album])
    if not found:
        raise NotFound(f"{album} by {artist}")
    artist, album = found[0]["artist"], found[0]["album"]
    w, p = "media = 'music' AND artist = ? AND album = ?", [artist, album]
    head = db.query(f"""
        SELECT sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays, count(DISTINCT track) AS tracks,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days, 100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate,
               min(ts_local) AS first_ts, max(ts_local) AS last_ts FROM plays WHERE {w}""", p)[0]
    head["rank"] = db.scalar(f"""
        SELECT r FROM (SELECT artist, album, rank() OVER (ORDER BY sum(ms_played) DESC) AS r
                       FROM plays WHERE media = 'music' AND album IS NOT NULL GROUP BY 1, 2) WHERE artist = ? AND album = ?""",
                             [artist, album])
    tracks = db.query(f"""
        SELECT track, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays, 100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate
        FROM plays WHERE {w} AND track IS NOT NULL GROUP BY 1 ORDER BY plays DESC, hours DESC, track""", p)
    years = db.query(f"""SELECT CAST(year(ts_local) AS INTEGER) AS year, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays
                         FROM plays WHERE {w} GROUP BY 1 ORDER BY 1""", p)
    from .engine import run
    from .spec import QuerySpec
    monthly = run(db, QuerySpec(albums=[f"{album} — {artist}"], time_grain="month")).to_dict()
    return {"artist": artist, "album": album, "headline": head, "tracks": tracks, "years": years,
            "records": {"streak": _streak(db, w, p)}, "monthly": monthly}
