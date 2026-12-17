"""Backup and restore.

A backup is one .zip holding a manifest and one Parquet file per table. Parquet keeps
it readable by any future DuckDB version (or pandas, Excel via Power Query, etc.), unlike
a raw copy of the database file.

Restoring first makes an automatic backup of what you have now, then replaces the
library in a single transaction and checks the row counts against the manifest.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
import time
import zipfile
from pathlib import Path

from .db import Database

FORMAT = 1
TABLES = ["plays", "import_batches", "rejected_rows", "settings", "saved_questions",
          "mb_artists", "artist_genres", "mb_albums"]
CACHE_TABLES = {"mb_artists", "artist_genres", "mb_albums"}   # MusicBrainz cache; older backups don't have it
NAME_RE = re.compile(r"^sil-backup-[0-9]{8}-[0-9]{6}(?:-[a-z-]+)?\.zip$")
KEEP_AUTOMATIC = 5


class BackupError(ValueError):
    pass


def backup_dir(db: Database) -> Path:
    d = db.data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_backup(db: Database, kind: str = "") -> dict:
    while True:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = backup_dir(db) / f"sil-backup-{stamp}{'-' + kind if kind else ''}.zip"
        if not dest.exists():
            break
        time.sleep(1)  # two backups in the same second
    counts = {}
    with tempfile.TemporaryDirectory(prefix="sil-backup-") as tmp, db.lock:
        for t in TABLES:
            counts[t] = int(db.scalar(f"SELECT count(*) FROM {t}"))
            db.execute(f"COPY (SELECT * FROM {t}) TO '{Path(tmp, t + '.parquet').as_posix()}' (FORMAT parquet)")
        manifest = {"app": "spotify-intelligence-lab", "format": FORMAT,
                    "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "counts": counts, "timezone": db.timezone}
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
            for t in TABLES:
                z.write(Path(tmp, t + ".parquet"), t + ".parquet")
    if kind:
        _prune(db, kind)
    return {"name": dest.name, "size": dest.stat().st_size, **manifest}


def _prune(db: Database, kind: str) -> None:
    auto = sorted(p for p in backup_dir(db).glob(f"sil-backup-*-{kind}.zip"))
    for p in auto[:-KEEP_AUTOMATIC]:
        p.unlink()


def list_backups(db: Database) -> list[dict]:
    out = []
    for p in sorted(backup_dir(db).glob("sil-backup-*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(p) as z:
                m = json.loads(z.read("manifest.json"))
        except Exception:
            m = {"error": "unreadable"}
        out.append({"name": p.name, "size": p.stat().st_size, **m})
    return out


def backup_path(db: Database, name: str) -> Path:
    if not NAME_RE.match(name):
        raise BackupError("Not a backup name.")
    p = backup_dir(db) / name
    if not p.is_file():
        raise BackupError("No such backup.")
    return p


def restore_backup(db: Database, zip_path: Path) -> dict:
    """Replace the whole library with the backup's contents."""
    if not zipfile.is_zipfile(zip_path):
        raise BackupError("That file is not a backup zip.")
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        if "manifest.json" not in names:
            raise BackupError("That zip has no manifest.json, so it isn't a Spotify Intelligence Lab backup.")
        m = json.loads(z.read("manifest.json"))
        if m.get("app") != "spotify-intelligence-lab" or m.get("format") != FORMAT:
            raise BackupError("That backup is from a different app or an unsupported version.")
        tables = [t for t in TABLES if f"{t}.parquet" in names]
        if "plays" not in tables:
            raise BackupError("That backup has no plays table.")
        with tempfile.TemporaryDirectory(prefix="sil-restore-") as tmp:
            for t in tables:  # extract only the files we expect, to flat names
                Path(tmp, t + ".parquet").write_bytes(z.read(f"{t}.parquet"))
            safety = create_backup(db, "before-restore") if db.play_count() else None
            with db.lock:
                db.execute("BEGIN TRANSACTION")
                try:
                    for t in TABLES:
                        if t in tables or t not in CACHE_TABLES:   # an older backup keeps today's genre cache
                            db.execute(f"DELETE FROM {t}")
                    for t in tables:
                        db.execute(f"INSERT INTO {t} BY NAME SELECT * FROM read_parquet(?)",
                                   [Path(tmp, t + ".parquet").as_posix()])
                    got = {t: int(db.scalar(f"SELECT count(*) FROM {t}")) for t in tables}
                    want = {t: m["counts"][t] for t in tables if t in m.get("counts", {})}
                    if any(got[t] != want[t] for t in want):
                        raise BackupError(f"Row counts don't match the manifest ({got} vs {want}); nothing was changed.")
                    db.execute("COMMIT")
                except Exception:
                    db.execute("ROLLBACK")
                    raise
    return {"restored": got, "created_at": m.get("created_at"),
            "safety_backup": safety["name"] if safety else None}
