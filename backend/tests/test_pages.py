from collections import Counter

import pytest

from conftest import local_start
from sil.pages import NotFound, artist_page, track_page


def test_artist_page_numbers(db, raw_rows):
    rows = [r for r in raw_rows if r["master_metadata_album_artist_name"] == "Muse" and r["master_metadata_track_name"]]
    p = artist_page(db, "muse")  # any case
    h = p["headline"]
    assert p["artist"] == "Muse"
    assert h["hours"] == pytest.approx(sum(r["ms_played"] for r in rows) / 3.6e6)
    assert h["plays"] == sum(1 for r in rows if r["ms_played"] >= 30000)
    assert h["tracks"] == len({r["master_metadata_track_name"] for r in rows})
    assert h["active_days"] == len({local_start(r).date() for r in rows})
    by_year = Counter()
    for r in rows:
        by_year[local_start(r).year] += r["ms_played"]
    assert {y["year"]: round(y["hours"], 9) for y in p["years"]} == {k: round(v / 3.6e6, 9) for k, v in by_year.items()}
    assert sum(t["hours"] for t in p["tracks"]) == pytest.approx(h["hours"])  # Muse has under 25 songs
    assert p["monthly"]["series"] == ["Hours listened"]


def test_artist_rank_matches_ranking(db):
    from sil.engine import run
    from sil.spec import QuerySpec
    top = run(db, QuerySpec(split_by="artist", top_n=3)).rows
    for rank, name, _ in top:
        assert artist_page(db, name)["headline"]["rank"] == rank


def test_track_page(db, raw_rows):
    rows = [r for r in raw_rows if r["master_metadata_album_artist_name"] == "Muse"
            and r["master_metadata_track_name"] == "Pressure"]
    p = track_page(db, "Muse", "pressure")
    h = p["headline"]
    assert p["track"] == "Pressure"
    assert h["plays"] == sum(1 for r in rows if r["ms_played"] >= 30000)
    assert h["streams"] == len(rows)
    assert h["played_to_end"] == sum(1 for r in rows if r["reason_end"] == "trackdone")
    assert h["longest_ms"] == max(r["ms_played"] for r in rows)
    assert sum(r[1] for r in p["monthly"]["rows"]) == h["plays"]


def test_unknown_names(db):
    with pytest.raises(NotFound):
        artist_page(db, "Nobody Here At All")
    with pytest.raises(NotFound):
        track_page(db, "Muse", "Not A Song")
