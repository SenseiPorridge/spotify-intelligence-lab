"""The speed-ups must not change a single number.

Each faster query is checked against the plain, slower query it replaced (copied here as the reference),
and the answer cache is checked to never serve a stale answer.
"""

import json
import math
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sil import api, cache, charts, importer, musicdata
from sil.db import Database
from sil.importer import import_paths, set_timezone

ROOT = Path(__file__).resolve().parents[2]
GENRES = ["rock", "pop", "indie rock", "electronic", "hip hop", "metal", "folk", "jazz", "punk", "soul"]


@pytest.fixture(scope="module")
def mdb(sample_dir):
    """The sample library with made-up (but fixed) genres and release years for most artists and albums."""
    d = Database(":memory:")
    assert import_paths(d, [sample_dir]).status == "ok"
    artists = [r["a"] for r in d.query("SELECT DISTINCT lower(artist) AS a FROM plays WHERE artist IS NOT NULL ORDER BY 1")]
    for i, a in enumerate(artists):
        if i % 5 == 4:          # a fifth of the artists stay unknown
            continue
        for rank in range(1, 4):
            d.execute("INSERT INTO artist_genres VALUES (?, ?, ?, ?)", [a, GENRES[(i + rank * 3) % 10], 100 - rank, rank])
    d.execute("""INSERT INTO mb_albums (album_key, album, artist, status, release_year)
                 SELECT k, 'x', 'x', CASE WHEN row_number() OVER (ORDER BY k) % 7 = 0 THEN 'not_found' ELSE 'found' END,
                        1960 + (hash(k) % 64)::INTEGER
                 FROM (SELECT DISTINCT lower(album) || ' — ' || lower(coalesce(artist, '')) AS k
                       FROM plays WHERE album IS NOT NULL) t""")
    return d


# --------------------------------------------------------------------------- genres, decades, median, coverage

def old_summary(db, where, p, top):
    genres = db.query(f"""
        SELECT genre, sum(ms_played) / 3600000.0 AS hours, count(*) FILTER (WHERE ms_played >= 30000) AS plays,
               count(DISTINCT artist) AS artists
        FROM plays_g WHERE {where} GROUP BY 1 ORDER BY hours DESC, genre LIMIT ?""", p + [top])
    decades = db.query(f"""
        SELECT CAST(release_year // 10 * 10 AS INTEGER) AS decade, sum(ms_played) / 3600000.0 AS hours,
               count(*) FILTER (WHERE ms_played >= 30000) AS plays
        FROM plays_x WHERE {where} AND release_year IS NOT NULL GROUP BY 1 ORDER BY 1""", p)
    median = db.scalar(f"""SELECT quantile_disc(release_year, 0.5) FROM plays_x
                           WHERE {where} AND release_year IS NOT NULL AND ms_played >= 30000""", p)
    return genres, decades, median


def old_coverage(db, where, p):
    return db.query(f"""
        SELECT count(DISTINCT lower(x.artist)) AS artists,
               count(DISTINCT lower(x.artist)) FILTER (WHERE a.status IS NOT NULL AND a.status <> 'error') AS artists_checked,
               count(DISTINCT lower(x.artist)) FILTER (WHERE g.artist_key IS NOT NULL) AS artists_with_genres,
               count(DISTINCT lower(x.album) || ' — ' || lower(x.artist)) FILTER (WHERE x.album IS NOT NULL) AS albums,
               count(DISTINCT lower(x.album) || ' — ' || lower(x.artist)) FILTER (WHERE x.release_year IS NOT NULL) AS albums_with_year,
               coalesce(sum(x.ms_played), 0) AS ms,
               coalesce(sum(x.ms_played) FILTER (WHERE g.artist_key IS NOT NULL), 0) AS ms_genre,
               coalesce(sum(x.ms_played) FILTER (WHERE x.release_year IS NOT NULL), 0) AS ms_year
        FROM (SELECT * FROM plays_x WHERE {where}) x
        LEFT JOIN mb_artists a ON a.artist_key = lower(x.artist)
        LEFT JOIN (SELECT DISTINCT artist_key FROM artist_genres WHERE rank <= 3) g ON g.artist_key = lower(x.artist)
        WHERE x.artist IS NOT NULL""", p)[0]


import datetime as dt  # noqa: E402

PERIODS = [(None, None), (dt.date(2023, 1, 1), dt.date(2024, 1, 1)), (dt.date(2024, 6, 1), None),
           (None, dt.date(2020, 6, 1)), (dt.date(2024, 2, 1), dt.date(2024, 2, 9)),   # a planted gap: no plays
           (dt.date(2030, 1, 1), None)]


@pytest.mark.parametrize("date_from, date_to", PERIODS)
def test_genre_decade_median_summary_matches_the_plain_queries(mdb, date_from, date_to):
    w, p = ["media = 'music'"], []
    if date_from:
        w.append("ts_local >= ?")
        p.append(dt.datetime.combine(date_from, dt.time()))
    if date_to:
        w.append("ts_local < ?")
        p.append(dt.datetime.combine(date_to, dt.time()))
    where = " AND ".join(w)
    genres, decades, median = old_summary(mdb, where, p, 10)
    got = musicdata.summary(mdb, date_from, date_to, 10)
    assert [(g["genre"], g["hours"], g["plays"], g["artists"]) for g in got["genres"]] == \
        [(g["genre"], g["hours"], g["plays"], g["artists"]) for g in genres]
    assert [(d["decade"], d["hours"], d["plays"]) for d in got["decades"]] == \
        [(d["decade"], d["hours"], d["plays"]) for d in decades]
    assert got["median_release_year"] == median
    ref_cov = old_coverage(mdb, where, p)
    for k in ("artists", "artists_checked", "artists_with_genres", "albums", "albums_with_year"):
        assert got["coverage"][k] == ref_cov[k], k
    ms = ref_cov["ms"]
    assert got["coverage"]["genre_pct"] == (100.0 * ref_cov["ms_genre"] / ms if ms else 0.0)
    assert got["coverage"]["year_pct"] == (100.0 * ref_cov["ms_year"] / ms if ms else 0.0)


def test_median_year_is_the_plain_median_for_odd_and_even_counts(tmp_path):
    """quantile_disc picks the element at ceil(n/2); walking the per-year counts must pick the same one."""
    d = Database(":memory:")
    for n in range(1, 9):
        d.execute("DELETE FROM plays")
        d.execute("DELETE FROM mb_albums")
        for i in range(n):
            d.execute("""INSERT INTO plays (batch_id, ts_end, ts_start, ts_local, ms_played, media, track, artist, album, skipped)
                         VALUES (1, TIMESTAMPTZ '2024-01-01 10:00:00+00', TIMESTAMPTZ '2024-01-01 09:56:00+00',
                                 TIMESTAMP '2024-01-01 09:56:00', 240000, 'music', 't', 'a', ?, false)""", [f"alb{i}"])
            d.execute("INSERT INTO mb_albums (album_key, album, artist, status, release_year) VALUES (?, ?, 'a', 'found', ?)",
                      [f"alb{i} — a", f"alb{i}", 1990 + i * 3])
        want = d.scalar("SELECT quantile_disc(release_year, 0.5) FROM plays_x WHERE release_year IS NOT NULL AND ms_played >= 30000")
        assert musicdata.summary(d)["median_release_year"] == want, n
        assert want == 1990 + (math.ceil(n / 2) - 1) * 3


# --------------------------------------------------------------------------- habits (sessions)

def old_sessions(db, where, p, gap):
    sessions = db.query(f"""
        WITH s AS (SELECT ts_start, ts_end, ms_played, ts_local,
                          lag(ts_end) OVER (ORDER BY ts_start, ts_end) AS prev_end
                   FROM plays WHERE {where}),
        n AS (SELECT *, sum(CASE WHEN prev_end IS NULL OR ts_start - prev_end > INTERVAL '{gap} minutes'
                                 THEN 1 ELSE 0 END) OVER (ORDER BY ts_start, ts_end) AS sid FROM s),
        g AS (SELECT sid, min(ts_start) AS a, max(ts_end) AS b, count(*) AS streams, sum(ms_played) AS ms,
                     min(ts_local) AS local_start FROM n GROUP BY sid)
        SELECT count(*) AS sessions, avg(epoch(b - a)) / 60.0 AS avg_minutes, max(epoch(b - a)) / 60.0 AS longest_minutes,
               avg(streams) AS avg_streams, max(streams) AS most_streams
        FROM g""", p)[0]
    longest = db.query(f"""
        WITH s AS (SELECT ts_start, ts_end, ts_local, lag(ts_end) OVER (ORDER BY ts_start, ts_end) AS prev_end
                   FROM plays WHERE {where}),
        n AS (SELECT *, sum(CASE WHEN prev_end IS NULL OR ts_start - prev_end > INTERVAL '{gap} minutes'
                                 THEN 1 ELSE 0 END) OVER (ORDER BY ts_start, ts_end) AS sid FROM s)
        SELECT min(ts_local) AS start, epoch(max(ts_end) - min(ts_start)) / 60.0 AS minutes, count(*) AS streams
        FROM n GROUP BY sid ORDER BY minutes DESC, start LIMIT 1""", p)
    return sessions, longest[0] if longest else None


@pytest.mark.parametrize("date_from, date_to", PERIODS[:4])
def test_habits_sessions_match_the_two_query_version(db, date_from, date_to):
    start, end = charts._span(db, date_from, date_to)
    p = [charts._dtm(start), charts._dtm(end)]
    ref, ref_longest = old_sessions(db, "media = 'music' AND ts_local >= ? AND ts_local < ?", p, charts.SESSION_GAP_MINUTES)
    got = charts.habits(db, date_from, date_to)["sessions"]
    for k, v in ref.items():
        assert got[k] == pytest.approx(v, rel=1e-9), k   # averages: parallel sums differ in the last digit
    assert got["longest"]["start"] == ref_longest["start"] and got["longest"]["streams"] == ref_longest["streams"]
    assert got["longest"]["minutes"] == pytest.approx(ref_longest["minutes"], rel=1e-9)
    assert not db.query("SELECT 1 FROM duckdb_tables() WHERE table_name = '_sessions'")   # temp table cleaned up


# --------------------------------------------------------------------------- import

def _table_fingerprint(d):
    return d.scalar("SELECT sum(hash(p)::HUGEINT) FROM plays p")


def test_bulk_staging_loads_exactly_what_one_file_at_a_time_does(sample_dir, db):
    files = sorted(sample_dir.glob("Streaming_History_Audio_*.json"))
    one_by_one = Database(":memory:")
    one_by_one.execute(importer.STAGE_DDL)
    for f in files:
        importer._stage_extended(one_by_one, f, f.name)
    bulk = Database(":memory:")
    bulk.execute(importer.STAGE_DDL)
    importer._stage_many(bulk, [(f.name, f) for f in files], "extended")
    q = "SELECT sum(hash(s)::HUGEINT), count(*) FROM _stage s"
    assert bulk.query(q) == one_by_one.query(q)
    assert bulk.query("SELECT source_file, count(*) AS n FROM _stage GROUP BY 1 ORDER BY 1") == \
        one_by_one.query("SELECT source_file, count(*) AS n FROM _stage GROUP BY 1 ORDER BY 1")
    assert _table_fingerprint(db) is not None and db.play_count() == 131_932


def test_one_broken_file_is_skipped_and_the_rest_still_import(sample_dir, tmp_path):
    files = sorted(sample_dir.glob("Streaming_History_Audio_*.json"))[:3]
    folder = tmp_path / "export"
    folder.mkdir()
    for f in files:
        (folder / f.name).write_bytes(f.read_bytes())
    (folder / "Streaming_History_Audio_9999_0.json").write_text('[{"ts": "2024-01-01T00:00:00Z", "ms_played": 5, ')  # cut off
    d = Database(":memory:")
    r = import_paths(d, [folder])
    assert r.status == "ok"
    bad = [f for f in r.files if f.kind == "skipped"]
    assert [f.name for f in bad] == ["Streaming_History_Audio_9999_0.json"] and "could not read" in bad[0].note
    assert d.play_count() == sum(len(json.loads(f.read_text())) for f in files)
    assert [f.rows for f in r.files if f.kind == "extended"] == [len(json.loads(f.read_text())) for f in files]


# --------------------------------------------------------------------------- the answer cache

@pytest.fixture()
def fresh(sample_dir):
    d = Database(":memory:")
    import_paths(d, [sorted(sample_dir.glob("Streaming_History_Audio_*.json"))[0]])
    api.state.db, api.state.index = d, None
    return d, TestClient(api.app)


def test_cache_serves_repeat_requests_without_recomputing(fresh, monkeypatch):
    d, client = fresh
    calls = []
    real = charts.habits
    monkeypatch.setattr(charts, "habits", lambda *a, **k: calls.append(1) or real(*a, **k))
    first = client.get("/api/habits").json()
    assert client.get("/api/habits").json() == first and len(calls) == 1
    client.get("/api/habits", params={"date_from": "2020-01-01"})
    assert len(calls) == 2          # a different question is computed separately


def test_cache_is_dropped_when_the_library_changes(fresh, sample_dir):
    d, client = fresh
    before = client.get("/api/dashboard").json()["headline"]["plays"]
    ask = client.post("/api/ask", json={"text": "how many hours did I listen"}).json()["result"]
    more = sorted(sample_dir.glob("Streaming_History_Audio_*.json"))[1]
    import_paths(d, [more])
    assert client.get("/api/dashboard").json()["headline"]["plays"] > before
    assert client.post("/api/ask", json={"text": "how many hours did I listen"}).json()["result"] != ask


def test_cache_is_dropped_on_time_zone_change_and_clear(fresh):
    d, client = fresh
    def hours_by_day():
        return client.post("/api/ask", json={"text": "hours by hour of day"}).json()["result"]["rows"]
    london = hours_by_day()
    set_timezone(d, "Pacific/Auckland")
    assert hours_by_day() != london         # same plays, different local clock
    set_timezone(d, "Europe/London")
    assert hours_by_day() == london
    client.delete("/api/library")
    assert client.get("/api/status").json()["plays"] == 0
    assert client.get("/api/dashboard").json().get("empty") is True


def test_cache_notices_new_music_data(fresh):
    d, client = fresh
    g0 = client.get("/api/genres").json()
    assert g0["genres"] == []
    d.execute("INSERT INTO artist_genres SELECT lower(artist), 'rock', 5, 1 FROM plays WHERE artist IS NOT NULL GROUP BY 1")
    assert client.get("/api/genres").json()["genres"][0]["genre"] == "rock"


def test_data_version_is_cheap(fresh):
    import time
    d, _ = fresh
    t = time.perf_counter()
    for _ in range(20):
        cache.data_version(d)
    assert (time.perf_counter() - t) / 20 < 0.05
