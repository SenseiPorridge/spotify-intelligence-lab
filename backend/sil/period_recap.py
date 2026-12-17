"""Month and week recaps. Same exact SQL calculations as the year recap, over a calendar month or an ISO week."""

from __future__ import annotations

import datetime as dt
import re

from .charts import PLAY, BadRequest, _dtm
from .db import Database
from .engine import data_bounds


def parse_period(kind: str, key: str | None, default_day: dt.date) -> tuple[dt.date, dt.date, str]:
    """Return (start, exclusive end, canonical key). A missing key means the period holding default_day."""
    if kind not in ("month", "week"):
        raise BadRequest("kind must be month or week")
    try:
        if kind == "month":
            if key:
                if not re.fullmatch(r"\d{4}-\d{2}", key):
                    raise ValueError
                y, m = int(key[:4]), int(key[5:])
                a = dt.date(y, m, 1)
            else:
                a = default_day.replace(day=1)
            b = (a.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            return a, b, a.strftime("%Y-%m")
        if key:
            mt = re.fullmatch(r"(\d{4})-W(\d{2})", key)
            if not mt:
                raise ValueError
            a = dt.date.fromisocalendar(int(mt[1]), int(mt[2]), 1)
        else:
            a = default_day - dt.timedelta(days=default_day.isoweekday() - 1)
        iy, iw, _ = a.isocalendar()
        return a, a + dt.timedelta(days=7), f"{iy}-W{iw:02d}"
    except ValueError:
        raise BadRequest("Use a month like 2025-03 or a week like 2025-W10.") from None


def _label(kind: str, a: dt.date, b: dt.date) -> str:
    if kind == "month":
        return a.strftime("%B %Y")
    last = b - dt.timedelta(days=1)
    return f"{a.day} {a.strftime('%b')} – {last.day} {last.strftime('%b %Y')}"


def period_recap(db: Database, kind: str, key: str | None = None) -> dict:
    lo, hi = data_bounds(db)
    if lo is None:
        raise BadRequest("No listening history has been imported yet.")
    a, b, key = parse_period(kind, key, hi - dt.timedelta(days=1))
    if b <= lo or a >= hi:
        raise BadRequest(f"You have no listening history in {_label(kind, a, b)}.")
    p = [_dtm(a), _dtm(b)]
    w = "media = 'music' AND ts_local >= ? AND ts_local < ?"
    head = db.query(f"""
        SELECT coalesce(sum(ms_played), 0) / 3600000.0 AS hours, coalesce(sum(ms_played), 0) / 60000.0 AS minutes,
               {PLAY} AS plays, count(DISTINCT artist) AS artists,
               count(DISTINCT track || ' — ' || coalesce(artist, '')) AS tracks,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days,
               100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate
        FROM plays WHERE {w}""", p)[0]
    head["days_in_period"] = (b - a).days
    head["covers_full_period"] = lo <= a and hi >= b

    # The equally long previous period (previous month, or previous week)
    pa, pb, pkey = parse_period(kind, None, a - dt.timedelta(days=1))
    prev = None
    if pb > lo:
        prev = db.query(f"""SELECT coalesce(sum(ms_played), 0) / 3600000.0 AS hours, {PLAY} AS plays
                            FROM plays WHERE {w}""", [_dtm(pa), _dtm(pb)])[0]
        prev.update(key=pkey, label=_label(kind, pa, pb))
    na, nb, nkey = parse_period(kind, None, b)
    nxt = nkey if na < hi else None

    def top(key_expr: str) -> list[dict]:
        return db.query(f"""
            SELECT {key_expr} AS name, any_value(artist) AS artist, any_value(track) AS track, {PLAY} AS plays,
                   sum(ms_played) / 3600000.0 AS hours
            FROM plays WHERE {w} AND {key_expr} IS NOT NULL GROUP BY 1 ORDER BY plays DESC, hours DESC, name LIMIT 5""", p)

    by_day = {r["day"]: r for r in db.query(f"""
        SELECT CAST(ts_local AS DATE) AS day, sum(ms_played) / 3600000.0 AS hours, {PLAY} AS plays
        FROM plays WHERE {w} GROUP BY 1""", p)}
    days = []
    for i in range((b - a).days):
        d = a + dt.timedelta(days=i)
        r = by_day.get(d)
        days.append({"day": d, "hours": r["hours"] if r else 0.0, "plays": r["plays"] if r else 0,
                     "in_data": lo <= d < hi})
    busiest = max((x for x in days if x["hours"] > 0), key=lambda x: (x["hours"], -x["day"].toordinal()), default=None)

    hr = db.query(f"""SELECT CAST(hour(ts_local) AS INTEGER) AS h, sum(ms_played) / 3600000.0 AS hours
                      FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC, h LIMIT 1""", p)
    streak = db.query(f"""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays WHERE {w}),
        g AS (SELECT d, d - CAST(row_number() OVER (ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT min(d) AS start, max(d) AS "end", CAST(count(*) AS INTEGER) AS days FROM g
        GROUP BY grp ORDER BY days DESC, start LIMIT 1""", p)
    rep = db.query(f"""SELECT CAST(ts_local AS DATE) AS day, track, artist, {PLAY} AS n FROM plays
                       WHERE {w} AND track IS NOT NULL GROUP BY ALL ORDER BY n DESC, day LIMIT 1""", p)
    top_artist = top("artist")
    share = None
    if top_artist and head["hours"]:
        t = db.scalar(f"SELECT sum(ms_played) / 3600000.0 FROM plays WHERE {w} AND artist = ?", p + [top_artist[0]["name"]])
        share = 100.0 * t / head["hours"]
    new_artists = db.query(f"""
        WITH f AS (SELECT artist, min(ts_local) AS first_ts FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1)
        SELECT f.artist, sum(p.ms_played) / 3600000.0 AS hours, {PLAY} AS plays
        FROM f JOIN plays p USING (artist)
        WHERE f.first_ts >= ? AND f.first_ts < ? AND p.media = 'music' AND p.ts_local >= ? AND p.ts_local < ?
        GROUP BY 1 ORDER BY hours DESC, 1""", p + p)
    new_count = len(new_artists)
    if lo >= a:  # data starts inside the period: everything looks new, so don't claim discoveries
        new_artists, new_count = [], None
    return {
        "kind": kind, "key": key, "label": _label(kind, a, b), "range": {"from": a, "to": b - dt.timedelta(days=1)},
        "prev_key": pkey if pb > lo else None, "next_key": nxt, "headline": head, "previous": prev,
        "top_artists": top_artist, "top_tracks": top("track || ' — ' || coalesce(artist, '?')"),
        "top_albums": top("album || ' — ' || coalesce(artist, '?')"),
        "days": days, "busiest_day": busiest, "favourite_hour": hr[0] if hr else None,
        "longest_streak": streak[0] if streak else None,
        "most_replayed_day": rep[0] if rep and rep[0]["n"] >= 3 else None,
        "top_artist_share": share, "new_artists": {"count": new_count, "top": new_artists[:5]},
        "definitions": {"top": "Top five by plays (30 s or more), ties by hours then name.",
                        "comparison": f"Hours versus the previous {kind}.",
                        "week": "Weeks run Monday to Sunday (ISO weeks), in local time.",
                        "new": "Artists whose first-ever play in your whole history falls in this period."},
    }
