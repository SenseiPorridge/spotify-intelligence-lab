"""The sample generator: playlist source (default), Exportify CSV input, synthetic fallback."""
import json
import subprocess
import sys

from conftest import ROOT

GEN = ROOT / "tools" / "generate_sample.py"


def _run(out, *args):
    subprocess.run([sys.executable, str(GEN), "--out", str(out), "--target-plays", "30000", *args],
                   check=True, capture_output=True)
    rows = []
    for f in sorted(out.glob("Streaming_History_Audio_*.json")):
        rows += json.loads(f.read_text(encoding="utf-8"))
    return rows, json.loads((out / "sample_manifest.json").read_text())


def test_default_uses_the_playlist_with_real_uris(tmp_path):
    rows, m = _run(tmp_path)
    assert m["source"] == "playlist_musical_emporium.tsv"
    names = {a["name"] for a in m["artists"]}
    assert {"Muse", "The 1975", "Cavetown", "Keane"} <= names
    assert all(r["spotify_track_uri"].startswith("spotify:track:") and len(r["spotify_track_uri"]) == 36
               for r in rows if r["spotify_track_uri"])
    assert all(r["master_metadata_album_artist_name"] in names for r in rows if r["master_metadata_track_name"])


def test_exportify_csv_input(tmp_path):
    csv_path = tmp_path / "ex.csv"
    lines = ["Track URI,Track Name,Artist Name(s),Album Name,Duration (ms)"]
    for i in range(30):
        lines.append(f'spotify:track:{i:022d},"Song {i}, Pt. 1",Band {i % 6};Guest,Album {i % 3},{200_000 + i}')
    csv_path.write_text("\n".join(lines), encoding="utf-8")
    rows, m = _run(tmp_path / "out", "--playlist", str(csv_path))
    assert m["source"] == "ex.csv"
    assert {a["name"] for a in m["artists"]} == {f"Band {i}" for i in range(6)}
    assert any((r["master_metadata_track_name"] or "").endswith(", Pt. 1") for r in rows)


def test_synthetic_fallback(tmp_path):
    _, m = _run(tmp_path, "--synthetic")
    assert m["source"] == "synthetic" and len(m["artists"]) == 320
