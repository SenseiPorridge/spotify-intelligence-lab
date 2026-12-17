import json
import zipfile

import pytest

from sil import backup
from sil.db import Database
from sil.importer import import_paths
from sil.pages import list_saved, save_question
from sil.spec import QuerySpec


@pytest.fixture()
def lib(sample_dir, tmp_path):
    d = Database(tmp_path / "sil.duckdb")
    import_paths(d, [sample_dir])
    save_question(d, "Muse monthly", "Muse", QuerySpec(artists=["Muse"], time_grain="month"), pinned=True)
    return d


def test_backup_then_restore_round_trip(lib, tmp_path):
    before = lib.query("SELECT artist, sum(ms_played) AS ms FROM plays GROUP BY 1 ORDER BY 1")
    b = backup.create_backup(lib)
    assert b["counts"]["plays"] == lib.play_count() and b["counts"]["saved_questions"] == 1
    # Wreck the library, then restore.
    lib.execute("DELETE FROM plays WHERE artist = 'Muse'")
    lib.execute("DELETE FROM saved_questions")
    out = backup.restore_backup(lib, backup.backup_path(lib, b["name"]))
    assert out["restored"]["plays"] == b["counts"]["plays"]
    assert lib.query("SELECT artist, sum(ms_played) AS ms FROM plays GROUP BY 1 ORDER BY 1") == before
    assert [s["title"] for s in list_saved(lib)] == ["Muse monthly"]
    # The state just before the restore was kept automatically.
    assert out["safety_backup"] and backup.backup_path(lib, out["safety_backup"]).exists()


def test_restore_into_a_fresh_install(lib, tmp_path):
    b = backup.create_backup(lib)
    fresh = Database(tmp_path / "other" / "sil.duckdb") if (tmp_path / "other").mkdir() is None else None
    out = backup.restore_backup(fresh, backup.backup_path(lib, b["name"]))
    assert fresh.play_count() == lib.play_count()
    assert out["safety_backup"] is None
    # New imports and saves still get fresh ids after a restore.
    s = save_question(fresh, "Another", None, QuerySpec())
    assert s["id"] == 2


def test_bad_backups_are_refused_and_change_nothing(lib, tmp_path):
    n = lib.play_count()
    junk = tmp_path / "junk.zip"
    with zipfile.ZipFile(junk, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(lib, junk)
    wrong = tmp_path / "wrong.zip"
    with zipfile.ZipFile(wrong, "w") as z:
        z.writestr("manifest.json", json.dumps({"app": "something-else", "format": 1}))
    with pytest.raises(backup.BackupError):
        backup.restore_backup(lib, wrong)
    assert lib.play_count() == n


def test_tampered_counts_roll_back(lib, tmp_path):
    b = backup.backup_path(lib, backup.create_backup(lib)["name"])
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(b) as src, zipfile.ZipFile(bad, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "manifest.json":
                m = json.loads(data)
                m["counts"]["plays"] += 1
                data = json.dumps(m)
            dst.writestr(name, data)
    lib.execute("DELETE FROM plays WHERE artist = 'Muse'")
    n = lib.play_count()
    with pytest.raises(backup.BackupError):
        backup.restore_backup(lib, bad)
    assert lib.play_count() == n  # rolled back


def test_backup_names_cannot_escape_the_folder(lib):
    for name in ["../sil.duckdb", "sil-backup-x.zip", "/etc/passwd"]:
        with pytest.raises(backup.BackupError):
            backup.backup_path(lib, name)
