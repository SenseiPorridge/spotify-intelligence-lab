"""A small answer cache: repeat visits to a page cost nothing, and it can never show stale numbers.

Every answer is stored together with a "data version" of the library: how many plays there are and their
total time, the import count, the time zone, and the size and state of the optional MusicBrainz tables.
If anything that could change an answer changes (an import, a time zone change, a restore, a lookup
adding genres), the version differs and the whole cache is dropped before the next answer is served.
Nothing is written to disk; closing the app empties it.
"""

from __future__ import annotations

from typing import Callable

from .db import Database

MAX_ENTRIES = 256

# One small statement each: DuckDB answers a dozen tiny ones faster than one big statement with a dozen
# sub-selects. Row counts and the like are read from table metadata, so none of this scans the plays.
_VERSION_SQL = (
    "SELECT count(*), sum(ms_played) FROM plays",
    "SELECT max(id), count(*) FROM import_batches",
    "SELECT value FROM settings WHERE key = 'timezone'",
    "SELECT count(*), max(fetched_at), count(*) FILTER (WHERE status = 'found') FROM mb_albums",
    "SELECT count(*), max(fetched_at) FROM mb_artists",
    "SELECT count(*) FROM artist_genres",
)


def data_version(db: Database) -> tuple:
    with db.lock:
        return tuple(db.con.execute(q).fetchall() for q in _VERSION_SQL)


def cached(db: Database, key: tuple, compute: Callable[[], object]):
    """Return compute()'s answer for this key, reusing it while the library is unchanged."""
    with db.lock:
        version = data_version(db)
        store = getattr(db, "_answers", None)
        if store is None or store["version"] != version:
            store = db._answers = {"version": version, "items": {}}
        if key in store["items"]:
            return store["items"][key]
    value = compute()          # outside the lock: other requests are not held up by a slow answer
    with db.lock:
        if getattr(db, "_answers", None) is store:      # the library did not change while we computed
            if len(store["items"]) >= MAX_ENTRIES:
                store["items"].clear()
            store["items"][key] = value
    return value


def clear(db: Database) -> None:
    with db.lock:
        db._answers = None
