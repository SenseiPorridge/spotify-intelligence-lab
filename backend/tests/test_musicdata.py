"""Genres and release years (optional MusicBrainz lookup).

The network is never touched: a fake MusicBrainz answers in the real API's JSON shape (checked against
live answers on 17 Dec 2026). Every genre / decade answer from the engine is compared to a plain-Python
calculation over the raw export plus the fake's data.
"""

import datetime as dt
import io
import re
import urllib.error
import urllib.parse
import zlib
from collections import Counter, defaultdict

import pytest

from conftest import local_start
from sil import musicdata
from sil.db import Database
from sil.engine import QueryError, data_bounds, run
from sil.grammar import EntityIndex, parse
from sil.importer import import_paths
from sil.spec import QuerySpec as Q

POOL = ["alternative rock", "indie rock", "pop", "rock", "electronic", "hip hop", "synth-pop", "r&b",
        "folk", "indie pop", "post-punk", "dream pop"]


def h(s: str) -> int:
    return zlib.crc32(s.lower().encode())


def artist_missing(artist: str) -> bool:      # not in MusicBrainz at all
    return h(artist) % 11 == 0


def fake_genres(artist: str) -> list[tuple[str, int]]:
    """Votes per genre; some artists have none; ties are common so tie-breaking is exercised."""
    x = h(artist)
    if x % 7 == 0:
        return []
    picks = [POOL[(x >> (3 * i)) % len(POOL)] for i in range(5)]
    return [(g, 1 + ((x >> (2 * i)) % 3)) for i, g in enumerate(dict.fromkeys(picks))]


def fake_year(title: str, artist: str) -> int | None:
    x = h(title + "|" + artist)
    if x % 5 == 0 or artist_missing(artist):
        return None
    return 1960 + x % 66


def mbid(kind: str, name: str) -> str:
    return f"{kind}-{h(name):08x}"


def fake_fetch(url: str) -> dict:
    u = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    assert q["fmt"] == "json"
    path = u.path.removeprefix("/ws/2/")
    unesc = lambda s: re.sub(r"\\(.)", r"\1", s)  # noqa: E731
    if path == "release-group":
        m = re.fullmatch(r'releasegroup:"(.*)" AND artist:"(.*)"', q["query"])
        title, artist = unesc(m.group(1)), unesc(m.group(2))
        y = fake_year(title, artist)
        if y is None:
            return {"release-groups": []}
        credit = [{"name": artist, "artist": {"id": mbid("artist", artist), "name": artist}}]
        return {"release-groups": [
            # Decoys: a later single of the same name, and a same-titled album by someone else.
            {"id": mbid("single", title), "score": 100, "title": title, "primary-type": "Single",
             "first-release-date": f"{y + 3}-01-01", "artist-credit": credit},
            {"id": mbid("other", title), "score": 95, "title": title, "primary-type": "Album",
             "first-release-date": "1950", "artist-credit": [{"name": "Somebody Else", "artist": {"id": "x", "name": "Somebody Else"}}]},
            {"id": mbid("rg", title + artist), "score": 100, "title": title, "primary-type": "Album",
             "first-release-date": f"{y}-05-21", "artist-credit": credit},
        ]}
    if path == "artist":
        artist = unesc(re.fullmatch(r'artist:"(.*)"', q["query"]).group(1))
        if artist_missing(artist):
            return {"artists": [{"id": "nope", "score": 70, "name": artist + " Tribute Band"}]}
        return {"artists": [{"id": mbid("artist", artist), "score": 100, "name": artist, "sort-name": artist}]}
    if path.startswith("artist/"):
        assert q["inc"] == "genres"
        aid = path.split("/")[1]
        for a, gs in FAKE_ARTISTS.items():
            if mbid("artist", a) == aid:
                return {"id": aid, "name": a, "genres": [{"name": g, "count": c, "id": "g"} for g, c in gs]}
        return {"id": aid, "genres": []}
    raise AssertionError(url)


FAKE_ARTISTS: dict[str, list] = {}


def fast_client(fetch=fake_fetch) -> musicdata.Client:
    return musicdata.Client(fetch=fetch, min_interval=0, sleep=lambda s: None)


@pytest.fixture(scope="module")
def mdb(sample_dir, raw_rows):
    d = Database(":memory:")
    assert import_paths(d, [sample_dir]).status == "ok"
    for r in raw_rows:
        a = r["master_metadata_album_artist_name"]
        if a:
            FAKE_ARTISTS[a] = fake_genres(a)
    return d


@pytest.fixture(scope="module")
def looked_up(mdb):
    prog = musicdata.run_lookups(mdb, fast_client())
    assert prog.state == "done" and prog.errors == 0
    return mdb


# --------------------------------------------------------------------------- reference

def music(raw):
    return [r for r in raw if r["master_metadata_track_name"]]


def ref_top_genres(artist: str) -> list[str]:
    if artist_missing(artist):
        return []
    gs = sorted(fake_genres(artist), key=lambda g: (-g[1], g[0]))
    return [g for g, _ in gs[:3]]


def ref_year(album: str, artist: str) -> int | None:
    return fake_year(musicdata.clean_album(album), artist)


# --------------------------------------------------------------------------- matching

def test_clean_album_and_names():
    assert musicdata.clean_album("OK Computer (Remastered)") == "OK Computer"
    assert musicdata.clean_album("Rumours (Super Deluxe Edition)") == "Rumours"
    assert musicdata.clean_album("Abbey Road - Remastered 2019") == "Abbey Road"
    assert musicdata.clean_album("1989 (Taylor's Version)") == "1989 (Taylor's Version)"
    assert musicdata.clean_album("(What's the Story) Morning Glory?") == "(What's the Story) Morning Glory?"
    assert musicdata.norm_name("The 1975") == musicdata.norm_name("1975")
    assert musicdata.norm_name("Beyoncé") == musicdata.norm_name("BEYONCE")
    assert musicdata.norm_name("Simon & Garfunkel") == musicdata.norm_name("Simon and Garfunkel")


def test_strict_match_prefers_album_and_right_artist():
    c = fast_client()
    artist = next(a for a in ["Muse", "Keane", "Cavetown", "Lemaitre"] if not artist_missing(a))
    title = next(t for t in ["Origin of Symmetry", "Absolution", "Hopes and Fears", "Lemon Boy", "Drones"]
                 if fake_year(t, artist) is not None)
    info = musicdata.find_release_group(c, f"{title} (Deluxe)", artist)
    y = fake_year(title, artist)
    assert info["release_year"] == y and info["primary_type"] == "Album"   # not the later single
    assert info["artist_mbid"] == mbid("artist", artist)                    # not "Somebody Else"


def test_low_score_or_different_name_is_not_used():
    c = fast_client(lambda url: {"artists": [{"id": "a", "score": 100, "name": "Musel"},
                                             {"id": "b", "score": 80, "name": "Muse"}]})
    assert musicdata.search_artist(c, "Muse") is None


# --------------------------------------------------------------------------- client: rate limit and retries

def test_client_waits_between_requests_and_retries_when_busy():
    slept = []
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) <= 2:
            raise urllib.error.HTTPError(url, 503, "busy", {}, io.BytesIO(b""))
        return {"ok": 1}

    c = musicdata.Client(fetch=fetch, min_interval=1.1, sleep=slept.append)
    assert c.get("artist", query="x") == {"ok": 1}
    assert len(calls) == 3
    assert 2.0 in slept and 4.0 in slept                       # backoff after each 503
    c.last = __import__("time").monotonic()
    c.get("artist", query="y")
    assert any(1.0 < s <= 1.1 for s in slept)                  # never faster than 1 request per 1.1 s
    assert "User-Agent" not in calls[0]                         # (header is set in http_fetch)
    assert "SpotifyIntelligenceLab" in musicdata.USER_AGENT and "github.com" in musicdata.USER_AGENT


def test_network_failure_is_recorded_and_retried_next_time(sample_dir):
    d = Database(":memory:")
    import_paths(d, [sample_dir])

    def down(url):
        raise urllib.error.URLError("no internet")
    prog = musicdata.run_lookups(d, fast_client(down), limit=3)
    assert prog.errors >= 1 and "retry" in prog.message
    assert d.scalar("SELECT count(*) FROM mb_artists WHERE status = 'error'") + \
        d.scalar("SELECT count(*) FROM mb_albums WHERE status = 'error'") == prog.done
    artists, albums = musicdata.pending(d)
    assert len(artists) == d.scalar("SELECT count(DISTINCT lower(artist)) FROM plays WHERE media = 'music'")


# --------------------------------------------------------------------------- the job and the cache

def test_nothing_is_looked_up_until_asked(sample_dir):
    d = Database(":memory:")
    import_paths(d, [sample_dir])
    assert d.scalar("SELECT count(*) FROM mb_artists") == 0 and not musicdata.is_running()
    with pytest.raises(QueryError, match="Look up"):
        run(d, Q(split_by="genre"))
    assert run(d, Q()).total > 0          # ordinary questions don't need it


def test_limit_stops_early_most_listened_first(sample_dir):
    d = Database(":memory:")
    import_paths(d, [sample_dir])
    prog = musicdata.run_lookups(d, fast_client(), limit=5)
    assert prog.done == 5 and prog.state == "done"
    top = d.query("SELECT lower(artist) AS a FROM plays WHERE media='music' GROUP BY 1 ORDER BY sum(ms_played) DESC LIMIT 1")[0]["a"]
    assert d.scalar("SELECT count(*) FROM mb_artists WHERE artist_key = ?", [top]) == 1


def test_lookups_are_cached(looked_up):
    artists, albums = musicdata.pending(looked_up)
    assert artists == [] and albums == []
    c = fast_client()
    prog = musicdata.run_lookups(looked_up, c)
    assert c.requests == 0 and prog.done == 0


def test_cache_matches_the_fake(looked_up, raw_rows):
    for a in {r["master_metadata_album_artist_name"] for r in music(raw_rows)}:
        got = [r["genre"] for r in looked_up.query(
            "SELECT genre FROM artist_genres WHERE artist_key = ? AND rank <= 3 ORDER BY rank", [a.lower()])]
        assert got == ref_top_genres(a), a
    st = {r["artist_key"]: r for r in looked_up.query("SELECT * FROM mb_artists")}
    for a in list(FAKE_ARTISTS)[:50]:
        assert st[a.lower()]["status"] == ("not_found" if artist_missing(a) else "found")


# --------------------------------------------------------------------------- engine answers vs plain Python

Y23 = dict(date_from=dt.date(2023, 1, 1), date_to=dt.date(2024, 1, 1))


def test_top_genres_in_2023(looked_up, raw_rows):
    c = Counter()
    for r in music(raw_rows):
        if local_start(r).year == 2023:
            for g in ref_top_genres(r["master_metadata_album_artist_name"]):
                c[g] += r["ms_played"]
    ref = sorted(c.items(), key=lambda x: (-x[1], x[0]))[:10]
    got = run(looked_up, Q(split_by="genre", top_n=10, **Y23))
    assert [row[1] for row in got.rows] == [g for g, _ in ref]
    for row, (_, ms) in zip(got.rows, ref):
        assert row[2] == pytest.approx(ms / 3.6e6, abs=1e-9)
    assert any("Genres (MusicBrainz) are known for" in n for n in got.notes)


def test_genre_share_is_of_all_listening(looked_up, raw_rows):
    m = [r for r in music(raw_rows) if local_start(r).year == 2023]
    total = sum(r["ms_played"] for r in m)
    rock = sum(r["ms_played"] for r in m if "rock" in ref_top_genres(r["master_metadata_album_artist_name"]))
    got = run(looked_up, Q(genres=["rock"], percent=True, **Y23))
    assert got.total == pytest.approx(100.0 * rock / total)


def test_listening_by_release_decade(looked_up, raw_rows):
    c = Counter()
    for r in music(raw_rows):
        y = ref_year(r["master_metadata_album_album_name"], r["master_metadata_album_artist_name"])
        if y is not None and r["ms_played"] >= 30000:
            c[y // 10 * 10] += 1
    got = run(looked_up, Q(measure="plays", split_by="decade"))
    assert got.columns[0] == "decade"
    assert [row[0] for row in got.rows] == [f"{d}s" for d in sorted(c)]
    assert [row[1] for row in got.rows] == [c[d] for d in sorted(c)]
    assert any("Release years" in n for n in got.notes)


def test_top_artists_in_a_genre_released_in_the_90s(looked_up, raw_rows):
    c = Counter()
    for r in music(raw_rows):
        a = r["master_metadata_album_artist_name"]
        y = ref_year(r["master_metadata_album_album_name"], a)
        if "indie rock" in ref_top_genres(a) and y is not None and 1990 <= y <= 1999:
            c[a] += r["ms_played"]
    ref = sorted(c.items(), key=lambda x: (-x[1], x[0]))[:5]
    got = run(looked_up, Q(split_by="artist", top_n=5, genres=["Indie Rock"], released_from=1990, released_to=1999))
    assert [(row[1], pytest.approx(row[2])) for row in got.rows] == [(a, ms / 3.6e6) for a, ms in ref]


def test_genres_over_time_one_line_each(looked_up, raw_rows):
    want = ["pop", "rock"]
    ref = defaultdict(float)
    for r in music(raw_rows):
        t = local_start(r)
        if t.year == 2024:
            for g in ref_top_genres(r["master_metadata_album_artist_name"]):
                if g in want:
                    ref[(t.month, g)] += r["ms_played"] / 3.6e6
    got = run(looked_up, Q(time_grain="month", genres=want, date_from=dt.date(2024, 1, 1), date_to=dt.date(2025, 1, 1)))
    assert got.series == want
    for row in got.rows:
        for i, g in enumerate(want):
            assert row[i + 1] == pytest.approx(ref.get((row[0].month, g), 0.0), abs=1e-9)


def test_release_year_filter_total(looked_up, raw_rows):
    ms = sum(r["ms_played"] for r in music(raw_rows)
             if (y := ref_year(r["master_metadata_album_album_name"], r["master_metadata_album_artist_name"])) is not None
             and y < 2000)
    got = run(looked_up, Q(released_to=1999))
    assert got.total == pytest.approx(ms / 3.6e6)


def test_summary_median_and_coverage(looked_up, raw_rows):
    m = [r for r in music(raw_rows) if local_start(r).year == 2023]
    years = sorted(y for r in m if r["ms_played"] >= 30000 and
                   (y := ref_year(r["master_metadata_album_album_name"], r["master_metadata_album_artist_name"])) is not None)
    s = musicdata.summary(looked_up, dt.date(2023, 1, 1), dt.date(2024, 1, 1))
    assert s["median_release_year"] == years[(len(years) - 1) // 2]   # quantile_disc: lower middle
    total = sum(r["ms_played"] for r in m)
    with_genre = sum(r["ms_played"] for r in m if ref_top_genres(r["master_metadata_album_artist_name"]))
    assert s["coverage"]["genre_pct"] == pytest.approx(100.0 * with_genre / total)
    assert sum(d["pct"] for d in s["decades"]) == pytest.approx(100.0)


# --------------------------------------------------------------------------- the Ask box

@pytest.fixture(scope="module")
def ctx(looked_up):
    return EntityIndex.build(looked_up), data_bounds(looked_up)


@pytest.mark.parametrize("text, expect", [
    ("my top genres in 2023", dict(split_by="genre", top_n=10, date_from=dt.date(2023, 1, 1), date_to=dt.date(2024, 1, 1))),
    ("what genre did I listen to most last year", dict(split_by="genre", top_n=1)),
    ("listening by release decade", dict(split_by="decade", genres=[])),
    ("which decades do I listen to most", dict(split_by="decade")),
    ("hours by release year in 2024", dict(split_by="release_year", date_from=dt.date(2024, 1, 1))),
    ("how much indie rock did I listen to in 2024", dict(genres=["indie rock"], measure="hours", time_grain=None)),
    ("top 10 hip-hop songs", dict(genres=["hip hop"], split_by="track", top_n=10)),
    ("top artists in r&b", dict(genres=["r&b"], split_by="artist")),
    ("monthly hours of pop vs rock in 2024", dict(genres=["pop", "rock"], time_grain="month")),
    ("90s music by year", dict(released_from=1990, released_to=1999, time_grain="year")),
    ("which songs released before 2000 did I play most", dict(released_to=1999, split_by="track")),
    ("hours of music released in 2023", dict(released_from=2023, released_to=2023, date_from=None)),
    ("top songs from the 1980s in 2025", dict(released_from=1980, released_to=1989, date_from=dt.date(2025, 1, 1))),
    ("hours by genre", dict(split_by="genre")),
])
def test_ask_parses_genre_and_release_questions(ctx, text, expect):
    r = parse(text, ctx[0], ctx[1])
    assert r.spec is not None and r.unknown == [], (text, r.unknown, r.error)
    for k, v in expect.items():
        assert getattr(r.spec, k) == v, (text, k, getattr(r.spec, k))


def test_ask_genre_follow_up_and_chips(ctx):
    first = parse("my top artists in 2023", ctx[0], ctx[1]).spec
    r = parse("only indie rock", ctx[0], ctx[1], first)
    assert r.is_followup and r.spec.genres == ["indie rock"] and r.spec.split_by == "artist"
    r2 = parse("released in the 90s", ctx[0], ctx[1], r.spec)
    assert r2.spec.released_from == 1990 and r2.spec.genres == ["indie rock"]
    labels = [c["label"] for c in r2.chips]
    assert "genre: indie rock" in labels and "released in the 1990s" in labels


def test_ask_end_to_end_answer_is_exact(ctx, looked_up):
    r = parse("top 5 genres in 2023", ctx[0], ctx[1])
    a = run(looked_up, r.spec)
    b = run(looked_up, Q(split_by="genre", top_n=5, **Y23))
    assert a.rows == b.rows


# --------------------------------------------------------------------------- backup keeps the cache

def test_backup_round_trip_keeps_the_cache(looked_up, tmp_path, monkeypatch):
    from sil import backup
    monkeypatch.setenv("SIL_HOME", str(tmp_path))
    n = looked_up.scalar("SELECT count(*) FROM artist_genres")
    b = backup.create_backup(looked_up)
    assert b["counts"]["artist_genres"] == n
    d = Database(":memory:")
    backup.restore_backup(d, backup.backup_dir(d) / b["name"])
    assert d.scalar("SELECT count(*) FROM artist_genres") == n
    assert d.scalar("SELECT count(*) FROM mb_albums") == looked_up.scalar("SELECT count(*) FROM mb_albums")


# --------------------------------------------------------------------------- real MusicBrainz answers

# Trimmed copies of live answers fetched on 17 Dec 2026, to pin the parsing to the real JSON shape.
REAL_RG = {"created": "2026-12-17T17:29:35.185Z", "count": 1, "offset": 0, "release-groups": [{
    "id": "b1392450-e666-3926-a536-22c65f834433", "score": 100, "count": 39, "title": "OK Computer",
    "first-release-date": "1997-05-21", "primary-type": "Album",
    "artist-credit": [{"name": "Radiohead", "artist": {"id": "a74b1b7f-71a5-4011-9441-d0b5e4122711",
                                                       "name": "Radiohead", "sort-name": "Radiohead"}}]}]}
REAL_ARTIST = {"id": "a74b1b7f-71a5-4011-9441-d0b5e4122711", "name": "Radiohead", "type": "Group", "genres": [
    {"name": "alternative rock", "count": 43}, {"name": "ambient pop", "count": 1}, {"name": "art pop", "count": 3},
    {"count": 30, "name": "art rock"}, {"name": "britpop", "count": 2}, {"name": "electronic", "count": 14},
    {"name": "experimental rock", "count": 14}, {"name": "indie rock", "count": 5}, {"count": 19, "name": "rock"}]}


def test_real_answer_shapes():
    c = fast_client(lambda url: REAL_RG if "/release-group" in url else REAL_ARTIST)
    info = musicdata.find_release_group(c, "OK Computer (Remastered)", "Radiohead")
    assert info["release_year"] == 1997 and info["artist_mbid"] == "a74b1b7f-71a5-4011-9441-d0b5e4122711"
    gs = musicdata.artist_genres(c, info["artist_mbid"])
    assert [g for g, _ in gs[:3]] == ["alternative rock", "art rock", "rock"]
    assert gs[3:5] == [("electronic", 14), ("experimental rock", 14)]   # ties alphabetical


def test_api_status_and_summary(looked_up, monkeypatch):
    from fastapi.testclient import TestClient
    from sil import api
    monkeypatch.setattr(api.state, "db", looked_up)
    monkeypatch.setattr(api.state, "index", None)
    c = TestClient(api.app)
    st = c.get("/api/musicdata").json()
    assert st["pending"] == {"artists": 0, "albums": 0} and st["coverage"]["genre_pct"] > 50
    s = c.get("/api/genres", params={"date_from": "2023-01-01", "date_to": "2024-01-01"}).json()
    assert s["genres"] and s["median_release_year"]
    a = c.post("/api/ask", json={"text": "top 3 genres in 2023"}).json()
    assert a["result"]["columns"][1] == "genre" and len(a["result"]["rows"]) == 3
