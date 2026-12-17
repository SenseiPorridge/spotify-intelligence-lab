"""Optional genres and release years from MusicBrainz (https://musicbrainz.org), a free, open music database.

Nothing here runs unless the user presses "Look up" in the Data Library. Then, one request at a time
(MusicBrainz asks for at most one per second), it looks up:

1. each artist's most played album, as a MusicBrainz *release group*, which gives the album's first
   release year and identifies the artist exactly (the album's artist credit), so two bands with the
   same name are told apart;
2. the artist's genres (MusicBrainz genres with their vote counts), using that identity, or a search
   by name when no album matched;
3. every other album, for its release year.

Most-listened first, so the share of listening covered grows fastest. Every answer, including
"not found", is cached in the database (mb_artists, artist_genres, mb_albums) and never asked again
unless the user clears the cache. Only artist and album names are sent; no listening data leaves the PC.

Matching is deliberately strict: a result is used only when its name matches the export's name after
normalising case, accents, punctuation and edition words like "(Deluxe Edition)". A missed match only
lowers coverage, which every answer reports; a wrong match would put wrong numbers in answers.
"""

from __future__ import annotations

import math
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from .db import GENRES_PER_ARTIST, Database

API = "https://musicbrainz.org/ws/2"
USER_AGENT = "SpotifyIntelligenceLab/0.2 ( https://github.com/SenseiPorridge/spotify-intelligence-lab )"
MIN_INTERVAL = 1.1      # seconds between requests (MusicBrainz limit: 1 per second per client)
MIN_SCORE = 90          # MusicBrainz search score (0-100) a candidate needs
RETRIES = 4             # on 503 (busy / rate limited) and network errors, with growing waits

Fetch = Callable[[str], dict]


class LookupError_(RuntimeError):
    """A request failed after retries (network down, server busy)."""


# --------------------------------------------------------------------------- HTTP

def http_fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


class Client:
    """Rate-limited MusicBrainz client. `fetch` is swappable so tests never touch the network."""

    def __init__(self, fetch: Fetch = http_fetch, min_interval: float = MIN_INTERVAL,
                 sleep: Callable[[float], None] = time.sleep):
        self.fetch = fetch
        self.min_interval = min_interval
        self.sleep = sleep
        self.last = 0.0
        self.requests = 0

    def get(self, path: str, **params) -> dict:
        url = f"{API}/{path}?" + urllib.parse.urlencode({**params, "fmt": "json"})
        wait = 2.0
        for attempt in range(RETRIES + 1):
            gap = time.monotonic() - self.last
            if gap < self.min_interval:
                self.sleep(self.min_interval - gap)
            self.last = time.monotonic()
            self.requests += 1
            try:
                return self.fetch(url)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {}
                if e.code not in (429, 500, 502, 503, 504) or attempt == RETRIES:
                    raise LookupError_(f"MusicBrainz answered {e.code}") from e
                retry_after = e.headers.get("Retry-After") if e.headers else None
                self.sleep(float(retry_after) if retry_after and retry_after.isdigit() else wait)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt == RETRIES:
                    raise LookupError_(f"Couldn't reach MusicBrainz ({e})") from e
                self.sleep(wait)
            wait *= 2
        raise LookupError_("unreachable")


# --------------------------------------------------------------------------- name matching

_EDITION = re.compile(
    r"\s*[\(\[][^\)\]]*\b(?:deluxe|remaster(?:ed)?|edition|expanded|anniversary|bonus|version|reissue|mono|stereo|"
    r"special|collector'?s|super|live at|explicit|clean|tour)\b[^\)\]]*[\)\]]\s*$", re.I)
_DASH_EDITION = re.compile(
    r"\s+-\s+(?:.*\b(?:deluxe|remaster(?:ed)?|edition|expanded|anniversary|bonus|version|reissue|mono|stereo)\b.*)$", re.I)


def norm_name(s: str | None) -> str:
    """Case, accents, '&'/'and', punctuation and a leading 'The' don't matter."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = s.replace("&", " and ").replace("’", "'")
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[4:] if s.startswith("the ") else s


def clean_album(title: str) -> str:
    """'OK Computer (Remastered)' -> 'OK Computer'; '1989 (Taylor's Version)' is kept (a different album)."""
    t = title
    for _ in range(3):
        if "taylor's version" in t.lower():
            break
        new = _DASH_EDITION.sub("", _EDITION.sub("", t))
        if new == t or not new.strip():
            break
        t = new
    return t.strip()


def _lucene(s: str) -> str:
    return re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', r"\\\1", s)


# --------------------------------------------------------------------------- lookups

def find_release_group(client: Client, album: str, artist: str) -> dict | None:
    """Best release group for an album of the export, or None. Strict name match on title and artist."""
    title = clean_album(album)
    q = f'releasegroup:"{_lucene(title)}" AND artist:"{_lucene(artist)}"'
    res = client.get("release-group", query=q, limit=10)
    want_t, want_t2, want_a = norm_name(title), norm_name(album), norm_name(artist)
    good = []
    for rg in res.get("release-groups", []):
        if int(rg.get("score", 0)) < MIN_SCORE:
            continue
        if norm_name(rg.get("title")) not in (want_t, want_t2):
            continue
        credit = None
        for c in rg.get("artist-credit", []) or []:
            if not isinstance(c, dict):
                continue
            a = c.get("artist") or {}
            if want_a and want_a in (norm_name(a.get("name")), norm_name(c.get("name"))):
                credit = {"id": a.get("id"), "name": a.get("name") or c.get("name")}
                break
        if credit is None:
            continue
        year = _year(rg.get("first-release-date"))
        # Prefer albums over singles/EPs of the same name, then the earliest known release.
        kind = {"Album": 0, "EP": 1, "Single": 2}.get(rg.get("primary-type") or "", 3)
        good.append((kind, year or 9999, -int(rg.get("score", 0)), rg, credit))
    if not good:
        return None
    good.sort(key=lambda x: x[:3])
    _, _, _, rg, credit = good[0]
    return {"rg_mbid": rg["id"], "mb_title": rg.get("title"), "primary_type": rg.get("primary-type"),
            "first_release": rg.get("first-release-date") or None, "release_year": _year(rg.get("first-release-date")),
            "artist_mbid": credit.get("id"), "artist_name": credit.get("name")}


def search_artist(client: Client, artist: str) -> dict | None:
    """Artist by name; only an exact (normalised) name or alias match with a high score counts."""
    res = client.get("artist", query=f'artist:"{_lucene(artist)}"', limit=5)
    want = norm_name(artist)
    for a in res.get("artists", []):
        if int(a.get("score", 0)) < MIN_SCORE:
            continue
        names = [a.get("name"), a.get("sort-name")] + [x.get("name") for x in a.get("aliases", []) or []]
        if any(norm_name(n) == want for n in names if n):
            return {"mbid": a["id"], "mb_name": a.get("name")}
    return None


def artist_genres(client: Client, mbid: str) -> list[tuple[str, int]]:
    res = client.get(f"artist/{mbid}", inc="genres")
    out = [(g["name"].lower(), int(g.get("count", 0))) for g in res.get("genres", []) or [] if g.get("name")]
    out = [g for g in out if g[1] > 0]
    out.sort(key=lambda g: (-g[1], g[0]))
    return out


def _year(date: str | None) -> int | None:
    if date and re.match(r"^\d{4}", date):
        y = int(date[:4])
        return y if 1800 <= y <= 2100 else None
    return None


# --------------------------------------------------------------------------- storage

def album_key(album: str, artist: str | None) -> str:
    return f"{album.lower()} — {(artist or '').lower()}"


def _save_album(db: Database, album: str, artist: str, status: str, info: dict | None) -> None:
    i = info or {}
    db.execute("INSERT OR REPLACE INTO mb_albums VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())",
               [album_key(album, artist), album, artist, status, i.get("rg_mbid"), i.get("mb_title"),
                i.get("primary_type"), i.get("first_release"), i.get("release_year"), i.get("artist_mbid")])


def _save_artist(db: Database, artist: str, status: str, mbid: str | None, mb_name: str | None, how: str | None,
                 genres: list[tuple[str, int]]) -> None:
    key = artist.lower()
    with db.lock:
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("INSERT OR REPLACE INTO mb_artists VALUES (?, ?, ?, ?, ?, ?, now())",
                       [key, artist, status, mbid, mb_name, how])
            db.execute("DELETE FROM artist_genres WHERE artist_key = ?", [key])
            for rank, (g, votes) in enumerate(genres, 1):
                db.execute("INSERT INTO artist_genres VALUES (?, ?, ?, ?)", [key, g, votes, rank])
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise


def clear_cache(db: Database) -> None:
    for t in ("artist_genres", "mb_artists", "mb_albums"):
        db.execute(f"DELETE FROM {t}")


# --------------------------------------------------------------------------- the job

@dataclass
class Progress:
    state: str = "idle"            # idle | running | stopping | done | stopped | failed
    done: int = 0                  # lookups finished this run (artists + albums)
    todo: int = 0                  # lookups this run started with
    requests: int = 0
    current: str | None = None
    errors: int = 0
    message: str | None = None
    started_at: float | None = None
    finished_at: float | None = None

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        if self.state == "running" and self.done and self.started_at:
            per = (time.time() - self.started_at) / self.done
            d["eta_seconds"] = round(per * (self.todo - self.done))
        return d


@dataclass
class Job:
    progress: Progress = field(default_factory=Progress)
    thread: threading.Thread | None = None
    stop_flag: threading.Event = field(default_factory=threading.Event)
    on_change: Callable[[], None] | None = None   # e.g. refresh the Ask box's genre names


JOB = Job()


def pending(db: Database) -> tuple[list[dict], list[dict]]:
    """(artists, albums) not yet looked up (or that failed last time), most listened first."""
    artists = db.query("""
        SELECT any_value(p.artist) AS artist, lower(p.artist) AS k, sum(p.ms_played) AS ms
        FROM plays p LEFT JOIN mb_artists a ON a.artist_key = lower(p.artist)
        WHERE p.media = 'music' AND p.artist IS NOT NULL AND (a.status IS NULL OR a.status = 'error')
        GROUP BY 2 ORDER BY ms DESC, 2""")
    albums = db.query("""
        SELECT any_value(p.album) AS album, any_value(p.artist) AS artist,
               lower(p.album) || ' — ' || lower(coalesce(p.artist, '')) AS k, lower(p.artist) AS artist_k,
               sum(p.ms_played) AS ms
        FROM plays p LEFT JOIN mb_albums a ON a.album_key = lower(p.album) || ' — ' || lower(coalesce(p.artist, ''))
        WHERE p.media = 'music' AND p.album IS NOT NULL AND p.artist IS NOT NULL
          AND (a.status IS NULL OR a.status = 'error')
        GROUP BY 3, 4 ORDER BY ms DESC, 3""")
    return artists, albums


def run_lookups(db: Database, client: Client, limit: int | None = None, progress: Progress | None = None,
                stop: threading.Event | None = None, on_change: Callable[[], None] | None = None) -> Progress:
    """Do the lookups (blocking). limit caps the number of artists + albums looked up in this run."""
    prog = progress or Progress()
    stop = stop or threading.Event()
    artists, albums = pending(db)
    prog.todo = len(artists) + len(albums)
    if limit is not None:
        prog.todo = min(prog.todo, limit)
    prog.state, prog.started_at = "running", time.time()
    albums_by_artist: dict[str, list[dict]] = {}
    for al in albums:
        albums_by_artist.setdefault(al["artist_k"], []).append(al)
    done_albums: set[str] = set()

    def budget() -> bool:
        return not stop.is_set() and prog.done < prog.todo

    def do_album(al: dict) -> dict | None:
        prog.current = f"{al['album']} by {al['artist']}"
        try:
            info = find_release_group(client, al["album"], al["artist"])
            _save_album(db, al["album"], al["artist"], "found" if info else "not_found", info)
        except LookupError_:
            prog.errors += 1
            _save_album(db, al["album"], al["artist"], "error", None)
            info = None
        done_albums.add(al["k"])
        prog.done += 1
        prog.requests = client.requests
        return info

    try:
        # Pass 1: artists (via their most played album when possible), most listened first.
        for ar in artists:
            if not budget():
                break
            mbid = mb_name = how = None
            top_albums = albums_by_artist.get(ar["k"], [])
            if top_albums and prog.done + 1 < prog.todo:
                info = do_album(top_albums[0])
                if info and info.get("artist_mbid"):
                    mbid, mb_name, how = info["artist_mbid"], info["artist_name"], "album"
            if mbid is None:
                # The album may have been looked up in an earlier run.
                known = db.query("""SELECT artist_mbid FROM mb_albums WHERE status = 'found' AND artist_mbid IS NOT NULL
                                    AND lower(artist) = ? GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1""", [ar["k"]])
                if known:
                    mbid, mb_name, how = known[0]["artist_mbid"], ar["artist"], "album"
            prog.current = ar["artist"]
            try:
                if mbid is None:
                    hit = search_artist(client, ar["artist"])
                    if hit:
                        mbid, mb_name, how = hit["mbid"], hit["mb_name"], "search"
                genres = artist_genres(client, mbid) if mbid else []
                _save_artist(db, ar["artist"], "found" if mbid else "not_found", mbid, mb_name, how, genres)
            except LookupError_:
                prog.errors += 1
                _save_artist(db, ar["artist"], "error", None, None, None, [])
            prog.done += 1
            prog.requests = client.requests
            if on_change and prog.done % 25 == 0:
                on_change()
        # Pass 2: the remaining albums, for release years.
        for al in albums:
            if not budget():
                break
            if al["k"] not in done_albums:
                do_album(al)
        prog.state = "stopped" if stop.is_set() else "done"
        if prog.errors:
            prog.message = (f"{prog.errors} lookups failed (MusicBrainz busy or no internet). "
                            "Press Look up again later to retry just those.")
    except Exception as e:  # noqa: BLE001
        prog.state, prog.message = "failed", f"Stopped by an error: {e}"
    finally:
        prog.current = None
        prog.finished_at = time.time()
        prog.requests = client.requests
        if on_change:
            on_change()
    return prog


def start(db: Database, limit: int | None = None, client: Client | None = None) -> dict:
    if JOB.thread and JOB.thread.is_alive():
        return JOB.progress.to_dict()
    JOB.stop_flag = threading.Event()
    JOB.progress = Progress(state="running")
    c = client or Client()
    JOB.thread = threading.Thread(target=run_lookups, args=(db, c, limit, JOB.progress, JOB.stop_flag, JOB.on_change),
                                  daemon=True, name="musicbrainz")
    JOB.thread.start()
    return JOB.progress.to_dict()


def stop() -> dict:
    if JOB.thread and JOB.thread.is_alive():
        JOB.stop_flag.set()
        JOB.progress.state = "stopping"
    return JOB.progress.to_dict()


def is_running() -> bool:
    return bool(JOB.thread and JOB.thread.is_alive())


# --------------------------------------------------------------------------- coverage and summaries

def coverage(db: Database, where: str = "media = 'music'", params: list | None = None) -> dict:
    """How much of the listening (by time) has genres and release years. Exact, from the cache."""
    # Collapse the plays to one row per (artist, album) first, then join the small lookup tables to that:
    # same counts and sums as joining every play, without touching a million rows with the join.
    row = db.query(f"""
        WITH x AS (
            SELECT lower(artist) AS ak, lower(album) || ' — ' || lower(artist) AS albk, sum(ms_played) AS ms
            FROM plays WHERE {where} AND artist IS NOT NULL GROUP BY 1, 2)
        SELECT count(DISTINCT x.ak) AS artists,
               count(DISTINCT x.ak) FILTER (WHERE a.status IS NOT NULL AND a.status <> 'error') AS artists_checked,
               count(DISTINCT x.ak) FILTER (WHERE g.artist_key IS NOT NULL) AS artists_with_genres,
               count(DISTINCT x.albk) AS albums,
               count(DISTINCT x.albk) FILTER (WHERE m.release_year IS NOT NULL) AS albums_with_year,
               coalesce(sum(x.ms), 0) AS ms,
               coalesce(sum(x.ms) FILTER (WHERE g.artist_key IS NOT NULL), 0) AS ms_genre,
               coalesce(sum(x.ms) FILTER (WHERE m.release_year IS NOT NULL), 0) AS ms_year
        FROM x
        LEFT JOIN mb_artists a ON a.artist_key = x.ak
        LEFT JOIN (SELECT DISTINCT artist_key FROM artist_genres WHERE rank <= {GENRES_PER_ARTIST}) g
               ON g.artist_key = x.ak
        LEFT JOIN mb_albums m ON m.album_key = x.albk AND m.status = 'found'""", params or [])[0]
    ms = row.pop("ms") or 0
    row["genre_pct"] = 100.0 * row.pop("ms_genre") / ms if ms else 0.0
    row["year_pct"] = 100.0 * row.pop("ms_year") / ms if ms else 0.0
    row["albums_checked"] = int(db.scalar("SELECT count(*) FROM mb_albums WHERE status <> 'error'") or 0)
    row["looked_up_any"] = bool(db.scalar("SELECT count(*) FROM mb_artists") or db.scalar("SELECT count(*) FROM mb_albums"))
    return row


def status(db: Database) -> dict:
    artists, albums = pending(db)
    return {"coverage": coverage(db), "pending": {"artists": len(artists), "albums": len(albums)},
            "estimate_seconds": round((len(artists) * 2.5 + len(albums)) * MIN_INTERVAL),
            "job": JOB.progress.to_dict(), "running": is_running(),
            "genres_per_artist": GENRES_PER_ARTIST}


def summary(db: Database, date_from=None, date_to=None, top: int = 10) -> dict:
    """Top genres, listening by release decade and the median release year, for a period (music only)."""
    import datetime as dt
    w, p = ["media = 'music'"], []
    if date_from:
        w.append("ts_local >= ?")
        p.append(dt.datetime.combine(date_from, dt.time()))
    if date_to:
        w.append("ts_local < ?")
        p.append(dt.datetime.combine(date_to, dt.time()))
    where = " AND ".join(w)
    total = db.query(f"SELECT coalesce(sum(ms_played), 0) / 3600000.0 AS hours, "
                     f"count(*) FILTER (WHERE ms_played >= 30000) AS plays FROM plays WHERE {where}", p)[0]
    # Collapse the plays to one row per artist (and per album) first, then join the small genre / year
    # tables to that. The totals are the same as joining every play; it just avoids a million-row join.
    genres = db.query(f"""
        WITH a AS (SELECT artist, lower(artist) AS ak, sum(ms_played) AS ms,
                          count(*) FILTER (WHERE ms_played >= 30000) AS plays
                   FROM plays WHERE {where} AND artist IS NOT NULL GROUP BY 1, 2)
        SELECT g.genre, sum(a.ms) / 3600000.0 AS hours, sum(a.plays) AS plays, count(DISTINCT a.artist) AS artists
        FROM a JOIN artist_genres g ON g.artist_key = a.ak AND g.rank <= {GENRES_PER_ARTIST}
        GROUP BY 1 ORDER BY hours DESC, genre LIMIT ?""", p + [top])
    for g in genres:
        g["pct"] = 100.0 * g["hours"] / total["hours"] if total["hours"] else 0.0
    by_year = db.query(f"""
        WITH al AS (SELECT lower(album) || ' — ' || lower(coalesce(artist, '')) AS k, sum(ms_played) AS ms,
                           count(*) FILTER (WHERE ms_played >= 30000) AS plays
                    FROM plays WHERE {where} AND album IS NOT NULL GROUP BY 1)
        SELECT m.release_year AS year, sum(al.ms) AS ms, sum(al.plays) AS plays
        FROM al JOIN mb_albums m ON m.album_key = al.k AND m.status = 'found'
        WHERE m.release_year IS NOT NULL GROUP BY 1 ORDER BY 1""", p)
    by_decade: dict[int, list] = {}
    for r in by_year:
        d = by_decade.setdefault(int(r["year"] // 10 * 10), [0, 0])
        d[0] += r["ms"]
        d[1] += r["plays"]
    decades = [{"decade": k, "hours": v[0] / 3600000.0, "plays": v[1]} for k, v in sorted(by_decade.items())]
    known = sum(d["hours"] for d in decades)
    for d in decades:
        d["pct"] = 100.0 * d["hours"] / known if known else 0.0
    # Median release year of plays (30s+), each play counted once: the middle one of the sorted plays
    # (what quantile_disc(year, 0.5) picks), found by walking the per-year counts.
    n_plays = sum(r["plays"] for r in by_year)
    median = None
    if n_plays:
        target, seen = max(1, math.ceil(n_plays * 0.5)), 0
        for r in by_year:
            seen += r["plays"]
            if seen >= target:
                median = r["year"]
                break
    cov = coverage(db, where, p)
    return {"total": total, "genres": genres, "decades": decades, "median_release_year": median,
            "coverage": cov,
            "definitions": {
                "genres": f"Genres come from MusicBrainz, per artist: each play counts for each of its artist's "
                          f"top {GENRES_PER_ARTIST} genres (most votes), so shares add up to more than 100%. "
                          f"Share is of all music hours in the period.",
                "decades": "Release year is the first release of the album the play came from (MusicBrainz release "
                           "group). Shares are of the hours whose release year is known.",
                "median": "Half your plays (30s+) were of albums released in or before this year."}}
