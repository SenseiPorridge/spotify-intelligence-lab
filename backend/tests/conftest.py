"""Shared fixtures: the fictional sample export, generated fresh (same seed -> same files)."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from sil.db import Database  # noqa: E402
from sil.importer import import_paths  # noqa: E402

LONDON = ZoneInfo("Europe/London")


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("sample")
    subprocess.run([sys.executable, str(ROOT / "tools" / "generate_sample.py"), "--out", str(out)],
                   check=True, capture_output=True)
    return out


@pytest.fixture(scope="session")
def raw_rows(sample_dir) -> list[dict]:
    rows = []
    for f in sorted(sample_dir.glob("Streaming_History_Audio_*.json")):
        rows += json.loads(f.read_text(encoding="utf-8"))
    return rows


@pytest.fixture(scope="session")
def manifest(sample_dir) -> dict:
    return json.loads((sample_dir / "sample_manifest.json").read_text())


@pytest.fixture(scope="session")
def db(sample_dir) -> Database:
    d = Database(":memory:")
    report = import_paths(d, [sample_dir])
    assert report.status == "ok"
    return d


def local_start(row: dict) -> dt.datetime:
    """Reference implementation, independent of DuckDB: start time in UK local time."""
    end = dt.datetime.strptime(row["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    return (end - dt.timedelta(milliseconds=row["ms_played"])).astimezone(LONDON).replace(tzinfo=None)
