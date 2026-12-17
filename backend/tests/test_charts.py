"""Every figure in charts.py is checked against plain-Python sums over the raw sample files."""

import datetime as dt
from collections import Counter, defaultdict

import pytest

from conftest import local_start
from sil import charts
from sil.pages import NotFound


def music(raw_rows):
    return [r for r in raw_rows if r.get("master_metadata_track_name")]


def plays_of(rows, key):
    c = Counter()
    for r in rows:
        if r["ms_played"] >= 30000:
            c[key(r)] += 1
    return c


def test_top_artists_year(db, raw_rows):
    rows = [r for r in music(raw_rows) if local_start(r).year == 2025]
    res = charts.top_chart(db, "artist", dt.date(2025, 1, 1), dt.date(2026, 1, 1), sort="plays", limit=15)
    ref = plays_of(rows, lambda r: r["master_metadata_album_artist_name"])
    hours = defaultdict(float)
    for r in rows:
        hours[r["master_metadata_album_artist_name"]] += r["ms_played"] / 3.6e6
    for row in res["rows"]:
        assert row["plays"] == ref[row["name"]]
        assert row["hours"] == pytest.approx(hours[row["name"]])
    plays = [r["plays"] for r in res["rows"]]
    assert plays == sorted(plays, reverse=True)
    assert res["total_items"] == len({r["master_metadata_album_artist_name"] for r in rows})


def test_top_rank_change_matches_previous_year(db):
    this = charts.top_chart(db, "artist", dt.date(2025, 1, 1), dt.date(2026, 1, 1), limit=30)
    prev = charts.top_chart(db, "artist", dt.date(2024, 1, 1), dt.date(2025, 1, 1), limit=500, compare=False)
    assert this["previous"]["from"] == dt.date(2024, 1, 1) or this["previous"]["from"] < dt.date(2025, 1, 1)
    # previous period is 365 days, so it starts 2024-12-31 minus ... compare only where spans are identical
    lookup = {r["name"]: r["rank"] for r in charts.top_chart(db, "artist", this["previous"]["from"],
                                                           this["previous"]["to"] + dt.timedelta(days=1),
                                                           limit=500, compare=False)["rows"]}
    for r in this["rows"]:
        if r["name"] in lookup:
            assert r["prev_rank"] == lookup[r["name"]] and r["change"] == lookup[r["name"]] - r["rank"]
        else:
            assert r["prev_rank"] is None and r["is_new"]
    assert prev["rows"]


def test_top_all_time_has_no_comparison(db):
    res = charts.top_chart(db, "track")
    assert res["previous"] is None and all(r["change"] is None for r in res["rows"])
    assert len(res["rows"]) == 100


def test_top_bad_input(db):
    with pytest.raises(charts.BadRequest):
        charts.top_chart(db, "genre")
    with pytest.raises(charts.BadRequest):
        charts.top_chart(db, "artist", dt.date(2025, 5, 1), dt.date(2025, 4, 1))


def test_recap_headline(db, raw_rows):
    rows = [r for r in music(raw_rows) if local_start(r).year == 2025]
    rc = charts.recap(db, 2025)
    h = rc["headline"]
    assert h["hours"] == pytest.approx(sum(r["ms_played"] for r in rows) / 3.6e6)
    assert h["plays"] == sum(1 for r in rows if r["ms_played"] >= 30000)
    assert h["active_days"] == len({local_start(r).date() for r in rows})
    assert h["artists"] == len({r["master_metadata_album_artist_name"] for r in rows})
    prev = [r for r in music(raw_rows) if local_start(r).year == 2024]
    assert h["prev_year_hours"] == pytest.approx(sum(r["ms_played"] for r in prev) / 3.6e6)
    ref = plays_of(rows, lambda r: r["master_metadata_album_artist_name"]).most_common()
    assert rc["top_artists"][0]["plays"] == ref[0][1]
    per_day = defaultdict(int)
    for r in rows:
        per_day[local_start(r).date()] += r["ms_played"]
    best = max(per_day.items(), key=lambda kv: (kv[1], -kv[0].toordinal()))
    assert rc["busiest_day"]["day"] == best[0]
    assert len(rc["months"]) == len({local_start(r).month for r in rows})
    # the monthly top artist's hours are the real maximum that month
    by_m = defaultdict(lambda: defaultdict(int))
    for r in rows:
        by_m[local_start(r).month][r["master_metadata_album_artist_name"]] += r["ms_played"]
    for m in rc["months"]:
        assert m["top_artist_hours"] == pytest.approx(max(by_m[m["m"]].values()) / 3.6e6)


def test_recap_new_artists(db, raw_rows):
    first = {}
    for r in sorted(music(raw_rows), key=local_start):
        first.setdefault(r["master_metadata_album_artist_name"], local_start(r))
    expected = sum(1 for t in first.values() if t.year == 2025)
    assert charts.recap(db, 2025)["new_artists"]["count"] == expected


def test_recap_year_without_data(db):
    with pytest.raises(charts.BadRequest):
        charts.recap(db, 1999)


def test_activity_days(db, raw_rows):
    rows = [r for r in music(raw_rows) if local_start(r).year == 2024]
    act = charts.activity(db, 2024)
    assert len(act["days"]) == len({local_start(r).date() for r in rows})
    assert sum(d["plays"] for d in act["days"]) == sum(1 for r in rows if r["ms_played"] >= 30000)


def test_streaks(db, raw_rows):
    days = sorted({local_start(r).date() for r in music(raw_rows)})
    best = cur = 1
    for a, b in zip(days, days[1:]):
        cur = cur + 1 if (b - a).days == 1 else 1
        best = max(best, cur)
    h = charts.habits(db)
    assert h["streaks"]["longest"]["days"] == best
    ending = 1
    for a, b in zip(reversed(days[:-1]), reversed(days[1:])):
        if (b - a).days == 1:
            ending += 1
        else:
            break
    assert h["streaks"]["current"]["days"] == ending


def test_sessions(db, raw_rows):
    ev = []
    for r in music(raw_rows):
        end = dt.datetime.strptime(r["ts"], "%Y-%m-%dT%H:%M:%SZ")
        ev.append((end - dt.timedelta(milliseconds=r["ms_played"]), end))
    ev.sort()
    sessions, cur_start, cur_end = [], ev[0][0], ev[0][1]
    for s, e in ev[1:]:
        if s - cur_end > dt.timedelta(minutes=30):
            sessions.append((cur_start, cur_end))
            cur_start, cur_end = s, e
        else:
            cur_end = e   # like the SQL: compare with the previous stream in start order
    sessions.append((cur_start, cur_end))
    got = charts.habits(db)["sessions"]
    assert got["sessions"] == len(sessions)


def test_discovery_counts(db, raw_rows):
    first = {}
    for r in sorted(music(raw_rows), key=local_start):
        first.setdefault(r["master_metadata_album_artist_name"], local_start(r))
    d = charts.discovery(db)
    assert sum(m["artists"] for m in d["new_artists_by_month"]) == len(first)
    cutoff = max(local_start(r) for r in music(raw_rows)).date() + dt.timedelta(days=1) - dt.timedelta(days=180)
    last = {}
    for r in music(raw_rows):
        a = r["master_metadata_album_artist_name"]
        last[a] = max(last.get(a, dt.datetime.min), local_start(r))
    dormant = {a for a, t in last.items() if t < dt.datetime.combine(cutoff, dt.time())}
    assert {x["name"] for x in d["dormant"]} <= dormant


def test_history_search_and_paging(db, raw_rows):
    res = charts.history(db, q="muse", limit=20)
    ref = [r for r in music(raw_rows) if "muse" in (r["master_metadata_album_artist_name"] or "").lower()
           or "muse" in r["master_metadata_track_name"].lower() or "muse" in (r["master_metadata_album_album_name"] or "").lower()]
    assert res["total"] == len(ref)
    assert [r["ts_local"] for r in res["rows"]] == sorted((r["ts_local"] for r in res["rows"]), reverse=True)
    page2 = charts.history(db, q="muse", limit=20, offset=20)
    assert page2["rows"][0] != res["rows"][-1] and len(page2["rows"]) == min(20, max(0, len(ref) - 20))


def test_album_page(db, raw_rows):
    a = Counter((r["master_metadata_album_artist_name"], r["master_metadata_album_album_name"]) for r in music(raw_rows))
    (artist, album), _ = a.most_common(1)[0]
    p = charts.album_page(db, artist.lower(), album.upper())
    rows = [r for r in music(raw_rows) if r["master_metadata_album_artist_name"] == artist
            and r["master_metadata_album_album_name"] == album]
    assert p["headline"]["plays"] == sum(1 for r in rows if r["ms_played"] >= 30000)
    assert sum(t["plays"] for t in p["tracks"]) == p["headline"]["plays"]
    assert p["headline"]["tracks"] == len({r["master_metadata_track_name"] for r in rows})
    with pytest.raises(NotFound):
        charts.album_page(db, "Nobody", "Nothing")


def test_api_routes(db):
    from fastapi.testclient import TestClient
    from sil import api
    api.state.db = db
    api.state.index = None
    c = TestClient(api.app)
    assert len(c.get("/api/top", params={"kind": "album", "limit": 5}).json()["rows"]) == 5
    assert c.get("/api/top", params={"kind": "nope"}).status_code == 400
    assert c.get("/api/recap", params={"year": 2025}).json()["year"] == 2025
    assert c.get("/api/recap", params={"year": 1999}).status_code == 400
    assert c.get("/api/activity", params={"year": 2025}).json()["days"]
    assert "streaks" in c.get("/api/habits").json()
    assert "dormant" in c.get("/api/discovery").json()
    assert c.get("/api/history", params={"limit": 5}).json()["total"] > 5
    top = c.get("/api/top", params={"kind": "album", "limit": 1}).json()["rows"][0]
    assert c.get("/api/album", params={"artist": top["artist"], "album": top["name"].split(" — ")[0]}).status_code == 200
    assert c.get("/api/album", params={"artist": "x", "album": "y"}).status_code == 404


def test_platform_families(db, raw_rows):
    rows = music(raw_rows)
    got = {p["platform"]: p["plays"] for p in charts.habits(db)["platforms"]}
    android = sum(1 for r in rows if r["ms_played"] >= 30000 and "android" in (r["platform"] or "").lower())
    assert got["Android"] == android
    windows = sum(1 for r in rows if r["ms_played"] >= 30000 and "windows" in (r["platform"] or "").lower()
                  and not (r["platform"] or "").lower().startswith("web_player"))
    assert got["Windows"] == windows
