"""DuckDB storage: one file on disk holds every play and every import."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import duckdb

DEFAULT_TIMEZONE = "Europe/London"

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS batch_seq START 1;
CREATE TABLE IF NOT EXISTS import_batches (
    id            INTEGER PRIMARY KEY DEFAULT nextval('batch_seq'),
    imported_at   TIMESTAMPTZ DEFAULT now(),
    source_name   VARCHAR,
    fingerprint   VARCHAR,
    format        VARCHAR,
    files         VARCHAR[],
    rows_read     BIGINT,
    rows_accepted BIGINT,
    rows_rejected BIGINT,
    rows_duplicate BIGINT,
    status        VARCHAR
);
CREATE TABLE IF NOT EXISTS plays (
    batch_id     INTEGER,
    source_file  VARCHAR,
    ts_end       TIMESTAMPTZ NOT NULL,   -- Spotify's ts: when the stream stopped (UTC)
    ts_start     TIMESTAMPTZ NOT NULL,   -- ts_end - ms_played
    ts_local     TIMESTAMP NOT NULL,     -- ts_start in the user's time zone; all grouping uses this
    ms_played    BIGINT NOT NULL,
    media        VARCHAR NOT NULL,       -- music | podcast | audiobook | unknown
    track        VARCHAR,
    artist       VARCHAR,
    album        VARCHAR,
    track_uri    VARCHAR,
    episode      VARCHAR,
    show_name    VARCHAR,
    episode_uri  VARCHAR,
    audiobook    VARCHAR,
    chapter      VARCHAR,
    platform     VARCHAR,
    country      VARCHAR,
    reason_start VARCHAR,
    reason_end   VARCHAR,
    shuffle      BOOLEAN,
    skipped      BOOLEAN NOT NULL,
    offline      BOOLEAN,
    incognito    BOOLEAN
);
CREATE TABLE IF NOT EXISTS rejected_rows (
    batch_id   INTEGER,
    source_file VARCHAR,
    reason     VARCHAR,
    raw        VARCHAR
);
CREATE TABLE IF NOT EXISTS settings (key VARCHAR PRIMARY KEY, value VARCHAR);
CREATE TABLE IF NOT EXISTS saved_questions (
    id         INTEGER PRIMARY KEY,      -- assigned as max(id) + 1 (survives backup/restore)
    title      VARCHAR NOT NULL,
    question   VARCHAR,                  -- what was typed, if anything
    spec       VARCHAR NOT NULL,         -- QuerySpec as JSON; re-run live so answers follow new data
    pinned     BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- Optional music data looked up from MusicBrainz (see musicdata.py). A cache keyed by the names in
-- the export, so it survives re-imports and clearing the library. Nothing is fetched unless asked.
CREATE TABLE IF NOT EXISTS mb_artists (
    artist_key  VARCHAR PRIMARY KEY,     -- lower(artist) as in the export
    artist      VARCHAR,
    status      VARCHAR NOT NULL,        -- found | not_found | error
    mbid        VARCHAR,
    mb_name     VARCHAR,
    how         VARCHAR,                 -- album: identified through one of their albums; search: by name
    fetched_at  TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS artist_genres (
    artist_key  VARCHAR NOT NULL,
    genre       VARCHAR NOT NULL,        -- MusicBrainz genre name, lower case
    votes       INTEGER NOT NULL,
    rank        INTEGER NOT NULL,        -- 1 = most votes (ties alphabetical)
    PRIMARY KEY (artist_key, genre)
);
CREATE TABLE IF NOT EXISTS mb_albums (
    album_key     VARCHAR PRIMARY KEY,   -- lower(album) || ' — ' || lower(artist)
    album         VARCHAR,
    artist        VARCHAR,
    status        VARCHAR NOT NULL,      -- found | not_found | error
    rg_mbid       VARCHAR,               -- MusicBrainz release group
    mb_title      VARCHAR,
    primary_type  VARCHAR,
    first_release VARCHAR,               -- as MusicBrainz gives it: YYYY, YYYY-MM or YYYY-MM-DD
    release_year  INTEGER,
    artist_mbid   VARCHAR,
    fetched_at    TIMESTAMPTZ DEFAULT now()
);
"""

# Plays with the release year of their album (NULL when unknown), and plays joined to their artist's
# top genres (one row per play and genre). Only the engine's genre/year questions read these.
GENRES_PER_ARTIST = 3
VIEWS = f"""
CREATE OR REPLACE VIEW plays_x AS
    SELECT p.*, a.release_year
    FROM plays p
    LEFT JOIN mb_albums a
      ON a.album_key = lower(p.album) || ' — ' || lower(coalesce(p.artist, '')) AND a.status = 'found';
CREATE OR REPLACE VIEW plays_g AS
    SELECT x.*, g.genre
    FROM plays_x x
    JOIN artist_genres g ON g.artist_key = lower(x.artist) AND g.rank <= {GENRES_PER_ARTIST};
"""


def default_db_path() -> Path:
    env = os.environ.get("SIL_DB")
    if env:
        return Path(env)
    base = Path(os.environ.get("SIL_HOME", Path.home() / ".spotify-intelligence-lab"))
    base.mkdir(parents=True, exist_ok=True)
    return base / "sil.duckdb"


class Database:
    """A single DuckDB connection guarded by a lock (the app is single-user)."""

    def __init__(self, path: str | Path | None = None):
        self.path = str(path) if path is not None else str(default_db_path())
        self.con = duckdb.connect(self.path)
        self.lock = threading.RLock()
        self.con.execute(SCHEMA)
        self.con.execute(VIEWS)

    # --- helpers -----------------------------------------------------------
    def query(self, sql: str, params: list | dict | None = None) -> list[dict]:
        with self.lock:
            cur = self.con.execute(sql, params or [])
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def scalar(self, sql: str, params: list | None = None):
        with self.lock:
            row = self.con.execute(sql, params or []).fetchone()
            return row[0] if row else None

    def execute(self, sql: str, params: list | None = None) -> None:
        with self.lock:
            self.con.execute(sql, params or [])

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        v = self.scalar("SELECT value FROM settings WHERE key = ?", [key])
        return default if v is None else v

    def set_setting(self, key: str, value: str) -> None:
        self.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", [key, value])

    @property
    def timezone(self) -> str:
        return self.get_setting("timezone", DEFAULT_TIMEZONE)

    def play_count(self) -> int:
        return int(self.scalar("SELECT count(*) FROM plays") or 0)

    @property
    def data_dir(self):
        from pathlib import Path
        if self.path == ":memory:":
            return Path(os.environ.get("SIL_HOME", Path.home() / ".spotify-intelligence-lab"))
        return Path(self.path).resolve().parent

    def close(self) -> None:
        self.con.close()
