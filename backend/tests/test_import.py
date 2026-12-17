import json
import zipfile

from sil.db import Database
from sil.importer import import_paths, set_timezone


def test_all_rows_imported(db, raw_rows):
    assert db.play_count() == len(raw_rows) == 131_221
    assert db.scalar("SELECT count(*) FROM rejected_rows") == 0


def test_ip_address_never_stored(db):
    cols = [r["column_name"] for r in db.query("SELECT column_name FROM information_schema.columns WHERE table_name='plays'")]
    assert not any("ip" == c or c.startswith("ip_") for c in cols)


def test_media_split(db, raw_rows):
    music = sum(1 for r in raw_rows if r["master_metadata_track_name"])
    pods = sum(1 for r in raw_rows if r["episode_show_name"])
    got = {r["media"]: r["n"] for r in db.query("SELECT media, count(*) AS n FROM plays GROUP BY 1")}
    assert got["music"] == music
    assert got["podcast"] == pods
    assert got["unknown"] == len(raw_rows) - music - pods


def test_reimport_same_files_is_noop(sample_dir):
    d = Database(":memory:")
    assert import_paths(d, [sample_dir]).status == "ok"
    again = import_paths(d, [sample_dir])
    assert again.status == "already_imported"
    assert d.play_count() == 131_221


def test_overlapping_files_are_deduplicated(sample_dir, tmp_path):
    d = Database(":memory:")
    files = sorted(sample_dir.glob("Streaming_History_Audio_*.json"))
    import_paths(d, files[:3])
    # A second export that overlaps the first by one file.
    r = import_paths(d, files[2:5])
    overlap = len(json.loads(files[2].read_text()))
    assert r.rows_duplicate == overlap
    expected = sum(len(json.loads(f.read_text())) for f in files[:5])
    assert d.play_count() == expected


def test_bad_rows_are_kept_with_reasons(tmp_path):
    rows = [
        {"ts": "2024-01-01T10:00:00Z", "ms_played": 200000, "master_metadata_track_name": "A",
         "master_metadata_album_artist_name": "X", "spotify_track_uri": "spotify:track:1", "platform": "p"},
        {"ts": "not a date", "ms_played": 1000, "master_metadata_track_name": "B"},
        {"ts": "2024-01-01T11:00:00Z", "ms_played": -5, "master_metadata_track_name": "C"},
        {"ts": "2024-01-01T12:00:00Z", "ms_played": None, "master_metadata_track_name": "D"},
    ]
    f = tmp_path / "Streaming_History_Audio_2024_0.json"
    f.write_text(json.dumps(rows))
    d = Database(":memory:")
    r = import_paths(d, [f])
    assert r.rows_accepted == 1
    assert r.rows_rejected == 3
    assert set(r.rejected_reasons) == {"missing or unreadable timestamp", "negative ms_played",
                                       "missing or unreadable ms_played"}


def test_two_identical_looking_plays_at_different_times_are_both_kept(tmp_path):
    base = {"ms_played": 200000, "master_metadata_track_name": "A", "master_metadata_album_artist_name": "X",
            "spotify_track_uri": "spotify:track:1", "platform": "p"}
    rows = [dict(base, ts="2024-01-01T10:00:00Z"), dict(base, ts="2024-01-01T10:03:20Z")]
    f = tmp_path / "Streaming_History_Audio_2024_0.json"
    f.write_text(json.dumps(rows))
    d = Database(":memory:")
    assert import_paths(d, [f]).rows_accepted == 2


def test_zip_with_folders_and_other_files(sample_dir, tmp_path):
    z = tmp_path / "my_spotify_data.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in sorted(sample_dir.glob("*.json"))[:2]:
            zf.write(f, f"Spotify Extended Streaming History/{f.name}")
        zf.writestr("Spotify Extended Streaming History/ReadMeFirst_ExtendedStreamingHistory.pdf", b"%PDF")
        zf.writestr("../../evil/Userdata.json", json.dumps({"username": "x"}))
    d = Database(":memory:")
    r = import_paths(d, [z])
    assert r.status == "ok"
    assert any(f.kind == "skipped" for f in r.files)
    assert d.play_count() > 0


def test_basic_account_data_format(tmp_path):
    f = tmp_path / "StreamingHistory_music_0.json"
    f.write_text(json.dumps([
        {"endTime": "2023-06-01 12:04", "artistName": "X", "trackName": "A", "msPlayed": 240000},
        {"endTime": "2023-06-01 12:08", "artistName": "Y", "trackName": "B", "msPlayed": 10000},
    ]))
    d = Database(":memory:")
    r = import_paths(d, [f])
    assert r.format == "basic" and r.rows_accepted == 2
    assert r.warnings  # tells the user to get the extended history
    row = d.query("SELECT ts_local, media FROM plays WHERE artist = 'X'")[0]
    assert row["media"] == "music"
    assert str(row["ts_local"]) == "2023-06-01 13:00:00"  # 12:04 UTC end - 4 min, BST = UTC+1


def test_local_time_handles_daylight_saving(tmp_path):
    rows = [  # 30s plays ending just after midnight UTC in winter and summer
        {"ts": "2024-01-15T00:00:30Z", "ms_played": 30000, "master_metadata_track_name": "W",
         "master_metadata_album_artist_name": "X", "spotify_track_uri": "u1", "platform": "p"},
        {"ts": "2024-07-15T00:00:30Z", "ms_played": 30000, "master_metadata_track_name": "S",
         "master_metadata_album_artist_name": "X", "spotify_track_uri": "u2", "platform": "p"},
    ]
    f = tmp_path / "Streaming_History_Audio_2024_0.json"
    f.write_text(json.dumps(rows))
    d = Database(":memory:")
    import_paths(d, [f])
    got = {r["track"]: str(r["ts_local"]) for r in d.query("SELECT track, ts_local FROM plays")}
    assert got == {"W": "2024-01-15 00:00:00", "S": "2024-07-15 01:00:00"}
    set_timezone(d, "America/New_York")
    got = {r["track"]: str(r["ts_local"]) for r in d.query("SELECT track, ts_local FROM plays")}
    assert got == {"W": "2024-01-14 19:00:00", "S": "2024-07-14 20:00:00"}
