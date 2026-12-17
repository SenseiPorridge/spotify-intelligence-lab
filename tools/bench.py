"""Benchmark the app on a big export, and fingerprint every answer so speed-ups can prove they change nothing.

    python tools/generate_sample.py --out /tmp/big --target-plays 1200000
    python tools/bench.py /tmp/big --db /tmp/big.duckdb --json timings.json

Imports the export into a fresh DuckDB file (the way the real app stores it), adds made-up genres and
release years to the MusicBrainz cache tables (so the genre/year questions can be timed without internet),
then calls every page's API and a set of Ask questions. For each request it records the first
("cold") time, the median of the following runs ("warm"), and a SHA-256 of the JSON answer.

Compare two runs with:  python tools/bench.py --compare before.json after.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

ASKS = [
    "monthly listening hours for Muse, The 1975, Cavetown, Lemaitre, Kid Cudi and Keane over the last four years",
    "monthly hours for my top 6 artists over the last 4 years",
    "top 10 songs in 2023",
    "who did I listen to most last year",
    "when do I listen?",
    "how many hours did I listen in 2024",
    "how many different artists per year",
    "skip rate by month in 2025",
    "hours by hour of day on weekends",
    "weekly minutes from jan 2024 to jun 2024",
    "most played albums since March 2025",
    "top 5 tracks of all time excluding skips",
    "cumulative hours by month",
    "top artists in the evening",
    "plays by country",
    "top 10 genres",
    "top 10 genres in 2023",
    "plays by decade",
    "top artists released after 2010",
    "daily hours for the last 12 years",
]


def scrub(x, parent_key=""):
    """Drop fields that legitimately differ between runs: file paths, import times, and the 'sample track'
    DuckDB picks (any_value) for an artist row, which is arbitrary even when nothing changed."""
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if k in ("db_path", "imported_at"):
                continue
            if k == "track" and parent_key in ("top_artists", "top_albums"):
                continue
            out[k] = scrub(v, k)
        if x.get("kind") in ("artist", "album") and isinstance(out.get("rows"), list):
            for r in out["rows"]:
                if isinstance(r, dict):
                    r.pop("track", None)
        return out
    if isinstance(x, list):
        return [scrub(v, parent_key) for v in x]
    if isinstance(x, float):      # parallel sums can differ in the last digits between runs
        return float(f"{x:.9g}")
    return x


def timed(fn, runs: int):
    times, out = [], None
    for _ in range(runs):
        t = time.perf_counter()
        out = fn()
        times.append(time.perf_counter() - t)
    return times, out


def seed_music_data(db) -> None:
    """Deterministic fake MusicBrainz cache so genre / release-year questions have something to join."""
    genres = ["rock", "pop", "indie rock", "electronic", "hip hop", "metal", "folk", "jazz", "punk", "soul"]
    db.execute("DELETE FROM artist_genres")
    db.execute("DELETE FROM mb_albums")
    db.execute("""INSERT INTO artist_genres
        SELECT k, g.genre, 100 - 10 * g.r, g.r
        FROM (SELECT DISTINCT lower(artist) AS k FROM plays WHERE artist IS NOT NULL) a,
             LATERAL (SELECT unnest(?::VARCHAR[]) AS genre, generate_subscripts(?::VARCHAR[], 1) AS r) g
        WHERE (hash(a.k || g.genre) % 4) = 0 AND g.r <= 4
        QUALIFY row_number() OVER (PARTITION BY a.k ORDER BY g.r) <= 3""", [genres, genres])
    db.execute("""INSERT INTO mb_albums (album_key, album, artist, status, release_year)
        SELECT lower(album) || ' — ' || lower(artist), any_value(album), any_value(artist), 'found',
               1965 + (hash(lower(any_value(album)) || lower(any_value(artist))) % 60)::INTEGER
        FROM plays WHERE album IS NOT NULL AND artist IS NOT NULL GROUP BY 1""")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("export", nargs="?", type=Path)
    ap.add_argument("--db", type=Path, default=Path("/tmp/sil-bench.duckdb"))
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--keep-db", action="store_true", help="reuse --db if it exists (skip the import)")
    ap.add_argument("--compare", nargs=2, type=Path)
    a = ap.parse_args()
    if a.compare:
        return compare(*a.compare)

    os.environ["SIL_HOME"] = str(a.db.parent)
    from fastapi.testclient import TestClient
    from sil import api
    from sil.db import Database
    from sil.importer import import_paths

    results: dict = {}
    if a.db.exists() and not a.keep_db:
        a.db.unlink()
        wal = Path(str(a.db) + ".wal")
        if wal.exists():
            wal.unlink()
    db = Database(a.db)
    if db.play_count() == 0:
        t = time.perf_counter()
        rep = import_paths(db, [a.export])
        results["import"] = {"seconds": round(time.perf_counter() - t, 2), "rows_read": rep.rows_read,
                             "rows_accepted": rep.rows_accepted, "status": rep.status,
                             "rows_fingerprint": str(db.scalar("SELECT sum(hash(p)::HUGEINT) FROM plays p")),
                             "keys_fingerprint": str(db.scalar("SELECT sum(hash(ts_end, ms_played, coalesce(track_uri, episode_uri, track, episode, ''), coalesce(platform, ''))::HUGEINT) FROM plays"))}
        print(f"import: {results['import']}", flush=True)
    if not db.scalar("SELECT count(*) FROM mb_albums"):
        seed_music_data(db)
    api.state.db = db
    api.state.index = None
    client = TestClient(api.app)

    top = lambda sql: db.query(sql)[0]
    artist = top("SELECT artist AS a FROM plays WHERE media='music' GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")["a"]
    trk = top("SELECT artist AS a, track AS t FROM plays WHERE media='music' GROUP BY 1,2 ORDER BY count(*) DESC LIMIT 1")
    alb = top("SELECT artist AS a, album AS b FROM plays WHERE media='music' AND album IS NOT NULL "
              "GROUP BY 1,2 ORDER BY count(*) DESC LIMIT 1")
    last_year = int(db.scalar("SELECT max(year(ts_local)) FROM plays")) - 1

    gets = [
        ("status", "/api/status", {}), ("quality", "/api/quality", {}), ("dashboard", "/api/dashboard", {}),
        ("dashboard (1 year)", "/api/dashboard", {"date_from": f"{last_year}-01-01", "date_to": f"{last_year + 1}-01-01"}),
        ("entities", "/api/entities", {"q": artist[:4]}),
        ("artist page", "/api/artist", {"name": artist}),
        ("track page", "/api/track", {"artist": trk["a"], "track": trk["t"]}),
        ("album page", "/api/album", {"artist": alb["a"], "album": alb["b"]}),
        ("top artists", "/api/top", {"kind": "artist"}), ("top tracks", "/api/top", {"kind": "track"}),
        ("top albums", "/api/top", {"kind": "album"}),
        ("top tracks (year)", "/api/top", {"kind": "track", "date_from": f"{last_year}-01-01", "date_to": f"{last_year + 1}-01-01"}),
        ("recap", "/api/recap", {"year": last_year}), ("activity", "/api/activity", {"year": last_year}),
        ("habits", "/api/habits", {}), ("discovery", "/api/discovery", {}),
        ("history", "/api/history", {"limit": 50}), ("history search", "/api/history", {"q": artist, "limit": 50}),
        ("genres", "/api/genres", {}), ("saved", "/api/saved", {}),
    ]
    ask_requests = [(f"ask: {q}", q) for q in ASKS]

    def record(name, call):
        times, resp = timed(call, a.runs)
        body = resp.json() if resp.status_code < 500 else {}
        digest = hashlib.sha256(json.dumps(scrub(body), sort_keys=True, default=str).encode()).hexdigest()[:16]
        results.setdefault("requests", {})[name] = {
            "status": resp.status_code, "cold": round(times[0], 3),
            "warm": round(statistics.median(times[1:]) if len(times) > 1 else times[0], 3), "sha": digest}
        r = results["requests"][name]
        print(f"{name[:62]:<62} {r['status']} cold {r['cold']:>7.3f}s  warm {r['warm']:>7.3f}s  {digest}", flush=True)

    for name, path, params in gets:
        record(name, lambda p=path, q=params: client.get(p, params=q))
    for name, q in ask_requests:
        record(name, lambda q=q: client.post("/api/ask", json={"text": q}))

    if a.json:
        a.json.write_text(json.dumps(results, indent=1))
    return 0


def compare(before: Path, after: Path) -> int:
    b, a = json.loads(before.read_text()), json.loads(after.read_text())
    print("| What | Before (cold / warm) | After (cold / warm) | Same answer |")
    print("|---|---|---|---|")
    if "import" in b and "import" in a:
        same_rows = b["import"].get("rows_fingerprint") == a["import"].get("rows_fingerprint")
        same_plays = b["import"].get("keys_fingerprint") == a["import"].get("keys_fingerprint")
        verdict = "yes, every row" if same_rows else (
            "yes: same plays (only which copy of a duplicated play is kept differs, as between any two runs)"
            if same_plays else "**NO**")
        print(f"| Import ({b['import']['rows_accepted']:,} plays) | {b['import']['seconds']}s | {a['import']['seconds']}s | {verdict} |")
    bad = 0
    for name, rb in b["requests"].items():
        ra = a["requests"].get(name)
        if not ra:
            continue
        same = rb["sha"] == ra["sha"] and rb["status"] == ra["status"]
        bad += not same
        print(f"| {name.replace('|', '/')} | {rb['cold']}s / {rb['warm']}s | {ra['cold']}s / {ra['warm']}s | {'yes' if same else '**NO**'} |")
    print(f"\n{bad} answers differ" if bad else "\nAll answers identical.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
