"""Home dashboard and data-quality report. Every figure is a direct SQL calculation."""

from __future__ import annotations

import datetime as dt

from .db import Database
from .engine import MIN_PLAY_MS, data_bounds


def _range_where(date_from: dt.date | None, date_to: dt.date | None, params: list, media: str = "music") -> str:
    w = []
    if media != "all":
        w.append("media = ?")
        params.append(media)
    if date_from:
        w.append("ts_local >= ?")
        params.append(dt.datetime.combine(date_from, dt.time()))
    if date_to:
        w.append("ts_local < ?")
        params.append(dt.datetime.combine(date_to, dt.time()))
    return ("WHERE " + " AND ".join(w)) if w else ""


def dashboard(db: Database, date_from: dt.date | None = None, date_to: dt.date | None = None) -> dict:
    lo, hi = data_bounds(db)
    if lo is None:
        return {"empty": True}
    p: list = []
    where = _range_where(date_from, date_to, p)
    head = db.query(f"""
        SELECT sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               count(DISTINCT track || ' — ' || coalesce(artist, '')) AS tracks,
               count(DISTINCT artist) AS artists,
               count(DISTINCT album || ' — ' || coalesce(artist, '')) AS albums,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days,
               100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate
        FROM plays {where}""", p)[0]
    start = date_from or lo
    end = date_to or hi
    days = max((end - start).days, 1)
    head["days_in_range"] = days
    head["hours_per_active_day"] = (head["hours"] or 0) / head["active_days"] if head["active_days"] else 0

    def top(kind: str, key: str, n: int = 10) -> list[dict]:
        pp: list = []
        w = _range_where(date_from, date_to, pp)
        w = f"{w} AND {key} IS NOT NULL" if w else f"WHERE {key} IS NOT NULL"
        return db.query(f"""
            SELECT {key} AS name, any_value(artist) AS artist, any_value(track) AS track,
                   sum(ms_played) / 3600000.0 AS hours,
                   count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays
            FROM plays {w} GROUP BY 1 ORDER BY hours DESC, name LIMIT {int(n)}""", pp)

    pp: list = []
    w = _range_where(date_from, date_to, pp)
    trend = db.query(f"""
        SELECT CAST(date_trunc('month', ts_local) AS DATE) AS month, sum(ms_played) / 3600000.0 AS hours
        FROM plays {w} GROUP BY 1 ORDER BY 1""", pp)

    return {
        "empty": False,
        "coverage": {"first_day": lo, "last_day": hi - dt.timedelta(days=1), "timezone": db.timezone},
        "range": {"from": start, "to": end - dt.timedelta(days=1)},
        "headline": head,
        "trend": trend,
        "top_artists": top("artist", "artist"),
        "top_tracks": top("track", "track || ' — ' || coalesce(artist, '?')"),
        "top_albums": top("album", "album || ' — ' || coalesce(artist, '?')"),
        "insights": _insights(db, date_from, date_to),
    }


def _insights(db: Database, date_from, date_to) -> list[dict]:
    out = []
    p: list = []
    w = _range_where(date_from, date_to, p)
    best = db.query(f"""
        SELECT CAST(date_trunc('month', ts_local) AS DATE) AS m, sum(ms_played) / 3600000.0 AS h
        FROM plays {w} GROUP BY 1 ORDER BY h DESC LIMIT 1""", p)
    if best:
        out.append({"kind": "record", "title": "Biggest month",
                    "text": f"{best[0]['m']:%B %Y}: {best[0]['h']:.1f} hours of music.",
                    "evidence": "Sum of ms played per calendar month (local time), music only."})
    p = []
    w = _range_where(date_from, date_to, p)
    streak = db.query(f"""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays {w}),
        g AS (SELECT d, d - CAST(row_number() OVER (ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT min(d) AS a, max(d) AS b, count(*) AS n FROM g GROUP BY grp ORDER BY n DESC, a LIMIT 1""", p)
    if streak:
        s = streak[0]
        out.append({"kind": "record", "title": "Longest daily streak",
                    "text": f"{s['n']} days in a row with music, {s['a']:%d %b %Y} to {s['b']:%d %b %Y}.",
                    "evidence": "Consecutive local calendar days with at least one music stream."})
    p = []
    w = _range_where(date_from, date_to, p)
    w2 = f"{w} AND track IS NOT NULL" if w else "WHERE track IS NOT NULL"
    rep = db.query(f"""
        SELECT CAST(ts_local AS DATE) AS d, track, artist, count(*) AS n FROM plays {w2}
          AND ms_played >= {MIN_PLAY_MS}
        GROUP BY ALL ORDER BY n DESC, d LIMIT 1""", p)
    if rep and rep[0]["n"] >= 3:
        r = rep[0]
        out.append({"kind": "record", "title": "Most replays in one day",
                    "text": f"“{r['track']}” by {r['artist']}: {r['n']} plays on {r['d']:%d %b %Y}.",
                    "evidence": "Plays of 30 seconds or more of one track on one local calendar day."})
    # Biggest new artist: first-ever play falls inside the last full year of the range.
    lo, hi = data_bounds(db)
    end = date_to or hi
    year = (end - dt.timedelta(days=1)).year
    new = db.query(f"""
        WITH firsts AS (SELECT artist, min(ts_local) AS first_ts FROM plays WHERE media = 'music'
                        AND artist IS NOT NULL GROUP BY 1)
        SELECT f.artist, f.first_ts, sum(p.ms_played) / 3600000.0 AS h
        FROM firsts f JOIN plays p USING (artist)
        WHERE year(f.first_ts) = ? AND year(p.ts_local) = ? AND p.media = 'music'
        GROUP BY 1, 2 ORDER BY h DESC LIMIT 1""", [year, year])
    if new and lo and lo.year < year:
        n = new[0]
        out.append({"kind": "discovery", "title": f"Biggest new artist of {year}",
                    "text": f"{n['artist']}: first played {n['first_ts']:%d %b %Y}, {n['h']:.1f} hours since in {year}.",
                    "evidence": "Artists whose first-ever play in your history falls in that year, ranked by hours that year."})
    return out


def quality(db: Database) -> dict:
    lo, hi = data_bounds(db)
    if lo is None:
        return {"empty": True, "imports": []}
    by_media = db.query("SELECT media, count(*) AS rows, sum(ms_played) / 3600000.0 AS hours FROM plays GROUP BY 1 ORDER BY 2 DESC")
    gaps = db.query("""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays),
        n AS (SELECT d, lead(d) OVER (ORDER BY d) AS nxt FROM d)
        SELECT d + 1 AS gap_from, nxt - 1 AS gap_to, CAST(nxt - d - 1 AS INTEGER) AS days
        FROM n WHERE nxt - d - 1 >= 3 ORDER BY days DESC, gap_from LIMIT 20""")
    per_year = db.query("""
        SELECT CAST(year(ts_local) AS INTEGER) AS year, count(*) AS rows, sum(ms_played) / 3600000.0 AS hours,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days
        FROM plays GROUP BY 1 ORDER BY 1""")
    rejected = db.query("SELECT reason, count(*) AS n FROM rejected_rows GROUP BY 1 ORDER BY 2 DESC")
    imports = db.query("""SELECT id, imported_at, source_name, format, rows_read, rows_accepted, rows_rejected,
                                 rows_duplicate, status FROM import_batches ORDER BY id""")
    countries = db.query("SELECT country, count(*) AS rows FROM plays GROUP BY 1 ORDER BY 2 DESC LIMIT 15")
    short = db.scalar(f"SELECT count(*) FROM plays WHERE ms_played < {MIN_PLAY_MS}")
    total = db.play_count()
    return {
        "empty": False,
        "coverage": {"first_day": lo, "last_day": hi - dt.timedelta(days=1),
                     "days": (hi - lo).days,
                     "active_days": db.scalar("SELECT count(DISTINCT CAST(ts_local AS DATE)) FROM plays")},
        "rows": total,
        "short_streams": short,
        "by_media": by_media,
        "gaps": gaps,
        "per_year": per_year,
        "rejected": rejected,
        "duplicates_skipped": sum(i["rows_duplicate"] or 0 for i in imports),
        "countries": countries,
        "imports": imports,
        "timezone": db.timezone,
        "definitions": DEFINITIONS,
    }


DEFINITIONS = {
    "hours": "Total time played, summing every stream however short. Music only unless you choose otherwise.",
    "plays": "Streams of 30 seconds or more (the threshold Spotify itself uses to count a stream).",
    "streams": "Every row in your export, including skips after a second or two.",
    "skip_rate": "Share of streams Spotify marked as skipped (or, in older exports, ended with the forward button).",
    "time": "Each stream is placed at the moment it started (Spotify's timestamp minus time played), "
            "in your chosen time zone with daylight saving handled.",
    "week": "Weeks start on Monday (ISO weeks).",
    "duplicates": "A row is a duplicate only when end time, ms played, item and device all match an existing row.",
}
