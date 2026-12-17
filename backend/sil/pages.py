"""Artist and track pages: your own listening for one artist or song, all exact SQL."""

from __future__ import annotations

from .db import Database
from .engine import MIN_PLAY_MS, run
from .spec import QuerySpec


class NotFound(LookupError):
    pass


def _streak(db: Database, where: str, params: list) -> dict | None:
    rows = db.query(f"""
        WITH d AS (SELECT DISTINCT CAST(ts_local AS DATE) AS d FROM plays WHERE {where}),
        g AS (SELECT d, d - CAST(row_number() OVER (ORDER BY d) AS INTEGER) AS grp FROM d)
        SELECT min(d) AS start, max(d) AS "end", count(*) AS days FROM g GROUP BY grp
        ORDER BY days DESC, start LIMIT 1""", params)
    return rows[0] if rows else None


def artist_page(db: Database, name: str) -> dict:
    found = db.query("SELECT artist FROM plays WHERE lower(artist) = lower(?) GROUP BY 1 "
                     "ORDER BY sum(ms_played) DESC LIMIT 1", [name])
    if not found:
        raise NotFound(name)
    artist = found[0]["artist"]
    w, p = "media = 'music' AND artist = ?", [artist]

    head = db.query(f"""
        SELECT sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               count(DISTINCT track) AS tracks, count(DISTINCT album) AS albums,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days,
               100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate,
               min(ts_local) AS first_ts, max(ts_local) AS last_ts
        FROM plays WHERE {w}""", p)[0]
    head["first_track"] = db.scalar(f"SELECT track FROM plays WHERE {w} ORDER BY ts_local LIMIT 1", p)
    head["last_track"] = db.scalar(f"SELECT track FROM plays WHERE {w} ORDER BY ts_local DESC LIMIT 1", p)
    total = db.scalar("SELECT sum(ms_played) FROM plays WHERE media = 'music'") or 1
    head["share"] = 100.0 * head["hours"] * 3600000.0 / total
    head["rank"] = db.scalar("""
        SELECT r FROM (SELECT artist, rank() OVER (ORDER BY sum(ms_played) DESC) AS r
                       FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1) WHERE artist = ?""", [artist])
    head["artists_total"] = db.scalar("SELECT count(DISTINCT artist) FROM plays WHERE media = 'music'")

    years = db.query(f"""
        WITH y AS (SELECT CAST(year(ts_local) AS INTEGER) AS year, artist, sum(ms_played) AS ms,
                          count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays
                   FROM plays WHERE media = 'music' AND artist IS NOT NULL GROUP BY 1, 2),
        r AS (SELECT *, rank() OVER (PARTITION BY year ORDER BY ms DESC) AS rank,
                     100.0 * ms / sum(ms) OVER (PARTITION BY year) AS share FROM y)
        SELECT year, ms / 3600000.0 AS hours, plays, rank, share FROM r WHERE artist = ? ORDER BY year""", [artist])

    tracks = db.query(f"""
        SELECT track, any_value(album) AS album, sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               CAST(min(ts_local) AS DATE) AS first_played
        FROM plays WHERE {w} AND track IS NOT NULL GROUP BY 1 ORDER BY hours DESC, track LIMIT 25""", p)
    albums = db.query(f"""
        SELECT album, sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays, count(DISTINCT track) AS tracks
        FROM plays WHERE {w} AND album IS NOT NULL GROUP BY 1 ORDER BY hours DESC, album LIMIT 15""", p)
    peak = db.query(f"""
        SELECT CAST(date_trunc('month', ts_local) AS DATE) AS month, sum(ms_played) / 3600000.0 AS hours
        FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC LIMIT 1""", p)
    best_day = db.query(f"""
        SELECT CAST(ts_local AS DATE) AS day, count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               sum(ms_played) / 3600000.0 AS hours
        FROM plays WHERE {w} GROUP BY 1 ORDER BY hours DESC LIMIT 1""", p)

    monthly = run(db, QuerySpec(artists=[artist], time_grain="month")).to_dict()
    clock = run(db, QuerySpec(artists=[artist], time_grain="hour", split_by="weekday")).to_dict()
    return {"artist": artist, "headline": head, "years": years, "tracks": tracks, "albums": albums,
            "records": {"peak_month": peak[0] if peak else None, "best_day": best_day[0] if best_day else None,
                        "streak": _streak(db, w, p)},
            "monthly": monthly, "clock": clock}


def track_page(db: Database, artist: str, track: str) -> dict:
    found = db.query("""SELECT artist, track FROM plays WHERE lower(artist) = lower(?) AND lower(track) = lower(?)
                        GROUP BY ALL ORDER BY sum(ms_played) DESC LIMIT 1""", [artist, track])
    if not found:
        raise NotFound(f"{track} by {artist}")
    artist, track = found[0]["artist"], found[0]["track"]
    w, p = "media = 'music' AND artist = ? AND track = ?", [artist, track]
    head = db.query(f"""
        SELECT sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               count(*) AS streams,
               count(*) FILTER (WHERE reason_end = 'trackdone') AS played_to_end,
               100.0 * avg(CASE WHEN skipped THEN 1 ELSE 0 END) AS skip_rate,
               max(ms_played) AS longest_ms,
               min(ts_local) AS first_ts, max(ts_local) AS last_ts,
               count(DISTINCT CAST(ts_local AS DATE)) AS active_days,
               list(DISTINCT album) AS albums
        FROM plays WHERE {w}""", p)[0]
    head["rank"] = db.scalar(f"""
        SELECT r FROM (SELECT artist, track, rank() OVER (ORDER BY count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) DESC) AS r
                       FROM plays WHERE media = 'music' AND track IS NOT NULL GROUP BY 1, 2)
        WHERE artist = ? AND track = ?""", [artist, track])
    head["rank_in_artist"] = db.scalar(f"""
        SELECT r FROM (SELECT track, rank() OVER (ORDER BY count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) DESC) AS r
                       FROM plays WHERE media = 'music' AND artist = ? AND track IS NOT NULL GROUP BY 1)
        WHERE track = ?""", [artist, track])
    years = db.query(f"""
        SELECT CAST(year(ts_local) AS INTEGER) AS year, count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays,
               sum(ms_played) / 3600000.0 AS hours FROM plays WHERE {w} GROUP BY 1 ORDER BY 1""", p)
    top_days = db.query(f"""
        SELECT CAST(ts_local AS DATE) AS day, count(*) FILTER (WHERE ms_played >= {MIN_PLAY_MS}) AS plays
        FROM plays WHERE {w} GROUP BY 1 ORDER BY plays DESC, day LIMIT 5""", p)
    monthly = run(db, QuerySpec(tracks=[f"{track} — {artist}"], measure="plays", time_grain="month")).to_dict()
    clock = run(db, QuerySpec(tracks=[f"{track} — {artist}"], measure="plays", time_grain="hour", split_by="weekday")).to_dict()
    return {"artist": artist, "track": track, "headline": head, "years": years, "top_days": top_days,
            "records": {"streak": _streak(db, w, p)}, "monthly": monthly, "clock": clock,
            "definitions": {"played_to_end": "Streams Spotify ended with 'trackdone' (the song finished).",
                            "longest_ms": "The longest single stream, a good estimate of the song's length."}}


# --------------------------------------------------------------------------- saved questions

def list_saved(db: Database) -> list[dict]:
    import json
    rows = db.query("SELECT id, title, question, spec, pinned, created_at FROM saved_questions ORDER BY pinned DESC, id DESC")
    for r in rows:
        r["spec"] = json.loads(r["spec"])
    return rows


def save_question(db: Database, title: str, question: str | None, spec: QuerySpec, pinned: bool = False) -> dict:
    title = title.strip()[:200] or "Untitled question"
    with db.lock:
        new_id = db.scalar(
            "INSERT INTO saved_questions (id, title, question, spec, pinned) "
            "VALUES ((SELECT coalesce(max(id), 0) + 1 FROM saved_questions), ?, ?, ?, ?) RETURNING id",
            [title, question, spec.model_dump_json(), pinned])
    return {"id": new_id, "title": title}


def update_saved(db: Database, qid: int, title: str | None = None, pinned: bool | None = None,
                 spec: QuerySpec | None = None) -> None:
    if db.scalar("SELECT count(*) FROM saved_questions WHERE id = ?", [qid]) == 0:
        raise NotFound(str(qid))
    if title is not None:
        db.execute("UPDATE saved_questions SET title = ? WHERE id = ?", [title.strip()[:200] or "Untitled question", qid])
    if pinned is not None:
        db.execute("UPDATE saved_questions SET pinned = ? WHERE id = ?", [pinned, qid])
    if spec is not None:
        db.execute("UPDATE saved_questions SET spec = ? WHERE id = ?", [spec.model_dump_json(), qid])


def delete_saved(db: Database, qid: int) -> None:
    db.execute("DELETE FROM saved_questions WHERE id = ?", [qid])
