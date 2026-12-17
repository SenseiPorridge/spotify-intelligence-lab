"""Import a Spotify data export (zip, folder or JSON files) into DuckDB.

Supported:
  * Extended Streaming History  (Streaming_History_Audio_*.json, Streaming_History_Video_*.json,
    and the older endsong_*.json). Every field Spotify sends except ip_addr is kept.
  * Account data "StreamingHistory*.json" (the short one-year export: endTime, artistName,
    trackName, msPlayed). It has fewer fields, and the report says so.

Rules:
  * Spotify's `ts` is when a stream stopped. We store it, and also ts_start = ts - ms_played;
    all "when did I listen" grouping uses the start time in the user's time zone.
  * The IP address is dropped at import and never stored.
  * A row is a duplicate only if end time, ms played, item URI and platform are all identical
    (what happens when overlapping exports are imported). Two real plays never share all four.
  * Rows that cannot be read are kept in rejected_rows with a reason, never silently dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .db import Database

MAX_MS = 12 * 3600 * 1000  # a single stream over 12 hours is treated as a broken row

EXTENDED_COLUMNS = {
    "ts": "VARCHAR", "platform": "VARCHAR", "ms_played": "VARCHAR", "conn_country": "VARCHAR",
    "master_metadata_track_name": "VARCHAR", "master_metadata_album_artist_name": "VARCHAR",
    "master_metadata_album_album_name": "VARCHAR", "spotify_track_uri": "VARCHAR",
    "episode_name": "VARCHAR", "episode_show_name": "VARCHAR", "spotify_episode_uri": "VARCHAR",
    "audiobook_title": "VARCHAR", "audiobook_chapter_title": "VARCHAR",
    "audiobook_chapter_uri": "VARCHAR",
    "reason_start": "VARCHAR", "reason_end": "VARCHAR", "shuffle": "VARCHAR", "skipped": "VARCHAR",
    "offline": "VARCHAR", "incognito_mode": "VARCHAR",
}
BASIC_COLUMNS = {
    "endTime": "VARCHAR", "artistName": "VARCHAR", "trackName": "VARCHAR", "msPlayed": "VARCHAR",
    "podcastName": "VARCHAR", "episodeName": "VARCHAR",
}


@dataclass
class FileReport:
    name: str
    kind: str          # extended | basic | skipped
    rows: int = 0
    note: str = ""


@dataclass
class ImportReport:
    batch_id: int | None
    status: str        # ok | already_imported | nothing_found
    source_name: str
    format: str = ""
    rows_read: int = 0
    rows_accepted: int = 0
    rows_rejected: int = 0
    rows_duplicate: int = 0
    rejected_reasons: dict[str, int] = field(default_factory=dict)
    files: list[FileReport] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------- file discovery

def _classify_name(name: str) -> str | None:
    base = Path(name).name
    if not base.lower().endswith(".json"):
        return None
    if re.match(r"(Streaming_History_(Audio|Video)_|endsong_)", base, re.I):
        return "extended"
    if re.match(r"StreamingHistory", base, re.I):
        return "basic"
    return "other"


def _sniff(path: Path) -> str:
    """Look at the first object in the file to decide its format."""
    with path.open("rb") as fh:
        head = fh.read(4096).decode("utf-8", "replace")
    if '"ts"' in head and '"ms_played"' in head:
        return "extended"
    if '"endTime"' in head and '"msPlayed"' in head:
        return "basic"
    return "other"


def _collect(paths: list[Path], workdir: Path) -> list[tuple[str, Path]]:
    """Return (display name, local path) for every JSON file found, extracting zips safely."""
    out: list[tuple[str, Path]] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            out += [(str(f.relative_to(p)), f) for f in sorted(p.rglob("*.json"))]
        elif zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                for i, info in enumerate(z.infolist()):
                    if info.is_dir() or not info.filename.lower().endswith(".json"):
                        continue
                    # Never trust paths inside a zip: write to a flat, numbered name.
                    dest = workdir / f"{i:04d}_{Path(info.filename).name}"
                    with z.open(info) as src, dest.open("wb") as dst:
                        while chunk := src.read(1 << 20):
                            dst.write(chunk)
                    out.append((info.filename, dest))
        elif p.suffix.lower() == ".json":
            out.append((p.name, p))
    return out


def _fingerprint(files: list[tuple[str, Path]]) -> str:
    h = hashlib.sha256()
    for name, path in sorted(files, key=lambda x: Path(x[0]).name):
        h.update(Path(name).name.encode())
        with path.open("rb") as fh:
            while chunk := fh.read(1 << 20):
                h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- staging SQL

def _cols(d: dict) -> str:
    return "{" + ", ".join(f"'{k}': '{v}'" for k, v in d.items()) + "}"


def _bool(expr: str) -> str:
    return f"TRY_CAST({expr} AS BOOLEAN)"


def _stage_extended(db: Database, path: Path, name: str) -> None:
    db.execute(f"""
        INSERT INTO _stage
        SELECT ?, TRY_CAST(ts AS TIMESTAMPTZ), TRY_CAST(ms_played AS BIGINT),
               master_metadata_track_name, master_metadata_album_artist_name,
               master_metadata_album_album_name, spotify_track_uri,
               episode_name, episode_show_name, spotify_episode_uri,
               audiobook_title, audiobook_chapter_title, audiobook_chapter_uri,
               platform, conn_country, reason_start, reason_end,
               {_bool('shuffle')}, {_bool('skipped')}, {_bool('offline')}, {_bool('incognito_mode')},
               ts AS raw_ts, ms_played AS raw_ms
        FROM read_json(?, format='array', columns={_cols(EXTENDED_COLUMNS)})
    """, [name, str(path)])


def _stage_basic(db: Database, path: Path, name: str) -> None:
    # endTime is UTC, minute precision ("2023-01-31 18:04").
    db.execute(f"""
        INSERT INTO _stage
        SELECT ?, TRY_CAST(endTime || ':00+00' AS TIMESTAMPTZ), TRY_CAST(msPlayed AS BIGINT),
               CASE WHEN podcastName IS NULL THEN trackName END,
               CASE WHEN podcastName IS NULL THEN artistName END,
               NULL, NULL,
               episodeName, podcastName, NULL, NULL, NULL, NULL,
               NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
               endTime, msPlayed
        FROM read_json(?, format='array', columns={_cols(BASIC_COLUMNS)})
    """, [name, str(path)])


def _stage_many(db: Database, items: list[tuple[str, Path]], kind: str) -> None:
    """Stage many files of one kind with a single read_json call (DuckDB then parses them in parallel).

    Same columns and conversions as _stage_extended / _stage_basic. Raises if any file is unreadable, and
    nothing is staged then (one INSERT statement), so the caller can fall back to one file at a time.
    """
    db.execute("CREATE OR REPLACE TEMP TABLE _names (path VARCHAR, name VARCHAR)")
    with db.lock:
        db.con.executemany("INSERT INTO _names VALUES (?, ?)", [[str(p), n] for n, p in items])
    paths = [str(p) for _, p in items]
    if kind == "extended":
        select = f"""
            r.filename, TRY_CAST(ts AS TIMESTAMPTZ), TRY_CAST(ms_played AS BIGINT),
            master_metadata_track_name, master_metadata_album_artist_name,
            master_metadata_album_album_name, spotify_track_uri,
            episode_name, episode_show_name, spotify_episode_uri,
            audiobook_title, audiobook_chapter_title, audiobook_chapter_uri,
            platform, conn_country, reason_start, reason_end,
            {_bool('shuffle')}, {_bool('skipped')}, {_bool('offline')}, {_bool('incognito_mode')},
            ts AS raw_ts, ms_played AS raw_ms"""
        cols = EXTENDED_COLUMNS
    else:
        select = """
            r.filename, TRY_CAST(endTime || ':00+00' AS TIMESTAMPTZ), TRY_CAST(msPlayed AS BIGINT),
            CASE WHEN podcastName IS NULL THEN trackName END,
            CASE WHEN podcastName IS NULL THEN artistName END,
            NULL, NULL,
            episodeName, podcastName, NULL, NULL, NULL, NULL,
            NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
            endTime, msPlayed"""
        cols = BASIC_COLUMNS
    db.execute(f"""
        INSERT INTO _stage
        SELECT {select}
        FROM read_json(?, format='array', columns={_cols(cols)}, filename=true) r
    """, [paths])
    # Swap the file path for the display name afterwards (an UPDATE keeps row order; a join would not).
    db.execute("UPDATE _stage SET source_file = n.name FROM _names n WHERE _stage.source_file = n.path")
    db.execute("DROP TABLE IF EXISTS _names")


STAGE_DDL = """
CREATE OR REPLACE TEMP TABLE _stage (
    source_file VARCHAR, ts_end TIMESTAMPTZ, ms_played BIGINT,
    track VARCHAR, artist VARCHAR, album VARCHAR, track_uri VARCHAR,
    episode VARCHAR, show_name VARCHAR, episode_uri VARCHAR,
    audiobook VARCHAR, chapter VARCHAR, chapter_uri VARCHAR,
    platform VARCHAR, country VARCHAR, reason_start VARCHAR, reason_end VARCHAR,
    shuffle BOOLEAN, skipped BOOLEAN, offline BOOLEAN, incognito BOOLEAN,
    raw_ts VARCHAR, raw_ms VARCHAR
)
"""

REJECT_REASON = f"""
CASE
  WHEN ts_end IS NULL THEN 'missing or unreadable timestamp'
  WHEN ms_played IS NULL THEN 'missing or unreadable ms_played'
  WHEN ms_played < 0 THEN 'negative ms_played'
  WHEN ms_played > {MAX_MS} THEN 'stream longer than 12 hours'
END
"""

DEDUPE_KEY = "ts_end, ms_played, coalesce(track_uri, episode_uri, chapter_uri, track, episode, ''), coalesce(platform, '')"


# --------------------------------------------------------------------------- main entry point

def import_paths(db: Database, paths: list[Path | str], source_name: str | None = None) -> ImportReport:
    paths = [Path(p) for p in paths]
    source_name = source_name or ", ".join(p.name for p in paths)
    with tempfile.TemporaryDirectory(prefix="sil-import-") as tmp:
        files = _collect(paths, Path(tmp))
        report = ImportReport(batch_id=None, status="nothing_found", source_name=source_name)

        usable: list[tuple[str, Path, str]] = []
        for name, path in files:
            kind = _classify_name(name)
            if kind in (None, "other"):
                kind = _sniff(path)
            if kind == "other":
                report.files.append(FileReport(name, "skipped", note="not a listening-history file"))
            else:
                usable.append((name, path, kind))
        if not usable:
            report.warnings.append("No Spotify listening-history JSON files were found.")
            return report

        fp = _fingerprint([(n, p) for n, p, _ in usable])
        prior = db.query("SELECT id FROM import_batches WHERE fingerprint = ? AND status = 'ok'", [fp])
        if prior:
            report.status = "already_imported"
            report.batch_id = prior[0]["id"]
            report.warnings.append("These exact files were imported before; nothing was changed.")
            return report

        kinds = {k for _, _, k in usable}
        report.format = "extended" if kinds == {"extended"} else ("basic" if kinds == {"basic"} else "mixed")
        if "basic" in kinds:
            report.warnings.append(
                "Some files are the short account-data history (no album, no skips, minute-precision "
                "times). Request 'Extended streaming history' from Spotify for full accuracy.")

        with db.lock:
            db.execute(STAGE_DDL)
            staged: dict[str, FileReport] = {}
            for kind in ("extended", "basic"):
                group = [(n, p) for n, p, k in usable if k == kind]
                if not group:
                    continue
                try:   # fast path: every file of this kind in one parallel read
                    _stage_many(db, group, kind)
                    counts = {r["source_file"]: int(r["n"]) for r in
                              db.query("SELECT source_file, count(*) AS n FROM _stage GROUP BY 1")}
                    for name, _ in group:
                        staged[name] = FileReport(name, kind, rows=counts.get(name, 0))
                except Exception:  # at least one file is unreadable: find it by going one file at a time
                    db.execute("DROP TABLE IF EXISTS _names")
                    for name, path in group:
                        try:
                            (_stage_extended if kind == "extended" else _stage_basic)(db, path, name)
                            n = db.scalar("SELECT count(*) FROM _stage WHERE source_file = ?", [name])
                            staged[name] = FileReport(name, kind, rows=int(n))
                        except Exception as exc:  # unreadable JSON: report it, keep going
                            staged[name] = FileReport(name, "skipped", note=f"could not read: {exc}"[:300])
            report.files += [staged[name] for name, _, _ in usable]

            report.rows_read = int(db.scalar("SELECT count(*) FROM _stage"))
            batch_id = int(db.scalar(
                "INSERT INTO import_batches (id, source_name, fingerprint, format, files, status) "
                "VALUES ((SELECT coalesce(max(id), 0) + 1 FROM import_batches), ?, ?, ?, ?, 'running') RETURNING id",
                [source_name, fp, report.format, [n for n, _, _ in usable]]))
            report.batch_id = batch_id

            # Rejected rows (kept, with the reason).
            db.execute(f"""
                INSERT INTO rejected_rows
                SELECT ?, source_file, {REJECT_REASON} AS reason,
                       to_json({{'ts': raw_ts, 'ms_played': raw_ms, 'track': track, 'artist': artist,
                                 'episode': episode}})::VARCHAR
                FROM _stage WHERE ({REJECT_REASON}) IS NOT NULL
            """, [batch_id])
            for r in db.query("SELECT reason, count(*) AS n FROM rejected_rows WHERE batch_id = ? GROUP BY 1",
                              [batch_id]):
                report.rejected_reasons[r["reason"]] = int(r["n"])
            report.rows_rejected = sum(report.rejected_reasons.values())

            # Good rows, de-duplicated within this batch and against everything already stored.
            tz = db.timezone
            db.execute(f"""
                CREATE OR REPLACE TEMP TABLE _good AS
                SELECT * FROM _stage WHERE ({REJECT_REASON}) IS NULL
                QUALIFY row_number() OVER (PARTITION BY {DEDUPE_KEY} ORDER BY source_file, rowid) = 1
            """)
            within_dupes = report.rows_read - report.rows_rejected - int(db.scalar("SELECT count(*) FROM _good"))
            before = db.play_count()
            db.execute(f"""
                INSERT INTO plays
                SELECT ?, g.source_file, g.ts_end,
                       g.ts_end - to_milliseconds(g.ms_played),
                       timezone(?, g.ts_end - to_milliseconds(g.ms_played)),
                       g.ms_played,
                       CASE WHEN g.track IS NOT NULL OR g.track_uri IS NOT NULL THEN 'music'
                            WHEN g.episode IS NOT NULL OR g.show_name IS NOT NULL OR g.episode_uri IS NOT NULL THEN 'podcast'
                            WHEN g.audiobook IS NOT NULL OR g.chapter_uri IS NOT NULL THEN 'audiobook'
                            ELSE 'unknown' END,
                       g.track, g.artist, g.album, g.track_uri, g.episode, g.show_name, g.episode_uri,
                       g.audiobook, g.chapter, g.platform, g.country, g.reason_start, g.reason_end,
                       g.shuffle, coalesce(g.skipped, g.reason_end = 'fwdbtn', false), g.offline, g.incognito
                FROM _good g
                WHERE NOT EXISTS (
                    SELECT 1 FROM plays p
                    WHERE p.ts_end = g.ts_end AND p.ms_played = g.ms_played
                      AND coalesce(p.track_uri, p.episode_uri, p.track, p.episode, '') =
                          coalesce(g.track_uri, g.episode_uri, g.chapter_uri, g.track, g.episode, '')
                      AND coalesce(p.platform, '') = coalesce(g.platform, ''))
            """, [batch_id, tz])
            report.rows_accepted = db.play_count() - before
            report.rows_duplicate = within_dupes + (int(db.scalar("SELECT count(*) FROM _good")) - report.rows_accepted)
            db.execute(
                "UPDATE import_batches SET rows_read=?, rows_accepted=?, rows_rejected=?, rows_duplicate=?, "
                "status='ok' WHERE id=?",
                [report.rows_read, report.rows_accepted, report.rows_rejected, report.rows_duplicate, batch_id])
            db.execute("DROP TABLE IF EXISTS _stage")
            db.execute("DROP TABLE IF EXISTS _good")
        report.status = "ok"
        if report.rows_duplicate:
            report.warnings.append(f"{report.rows_duplicate:,} rows were already in your library and were skipped.")
        return report


def set_timezone(db: Database, tz: str) -> None:
    """Change the display time zone and recompute local times (DST handled by DuckDB/ICU)."""
    with db.lock:
        db.scalar("SELECT timezone(?, TIMESTAMPTZ '2020-01-01 00:00:00+00')", [tz])  # validates
        db.set_setting("timezone", tz)
        db.execute("UPDATE plays SET ts_local = timezone(?, ts_start)", [tz])


def clear_library(db: Database) -> None:
    with db.lock:
        for t in ("plays", "rejected_rows", "import_batches"):
            db.execute(f"DELETE FROM {t}")
