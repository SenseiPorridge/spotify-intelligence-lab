"""The insights feed: every number in every finding is checked against plain-Python sums over the raw files.

The reference code below works only from the sample's JSON rows (start time in UK local time, 30-second
plays), never from the database, so a wrong SQL filter or an off-by-one date shows up as a mismatch.
"""

import datetime as dt
import json
from collections import Counter, defaultdict

import pytest
from fastapi.testclient import TestClient

from conftest import local_start
from sil import api, feed, grammar
from sil.db import Database
from sil.engine import data_bounds
from sil.importer import import_paths

END = dt.date(2026, 12, 1)   # day after the sample's last day
FIRST = dt.date(2019, 3, 1)


# --------------------------------------------------------------------------- reference helpers

def music(raw):
    return [r for r in raw if r.get("master_metadata_track_name") or r.get("spotify_track_uri")]


@pytest.fixture(scope="module")
def rows(raw_rows):
    """(local start, artist, track, ms, raw row) for music rows, in time order."""
    out = [(local_start(r), r["master_metadata_album_artist_name"], r["master_metadata_track_name"], r["ms_played"], r)
           for r in music(raw_rows)]
    out.sort(key=lambda x: (x[0], x[4]["ts"], x[4].get("spotify_track_uri") or ""))
    return out


def before(rows, as_of):
    lim = dt.datetime.combine(as_of, dt.time())
    return [x for x in rows if x[0] < lim]


def plays(rows, a: dt.date, b: dt.date, key=lambda x: x[1]) -> Counter:
    lo, hi = dt.datetime.combine(a, dt.time()), dt.datetime.combine(b, dt.time())
    return Counter(key(x) for x in rows if lo <= x[0] < hi and x[3] >= 30_000 and key(x) is not None)


def ctx(db, as_of=END):
    return feed.Context(db, as_of, FIRST)


def fact(item, label_start):
    hits = [f["value"] for f in item["facts"] if f["label"].startswith(label_start)]
    assert len(hits) == 1, (label_start, item["facts"])
    return hits[0]


# --------------------------------------------------------------------------- finders

@pytest.mark.parametrize("as_of", [END, dt.date(2025, 1, 1), dt.date(2022, 7, 15)])
def test_surges_match_python(db, rows, as_of):
    a, b = feed.latest_season(as_of)
    pa = feed.add_months(a, -3)
    cur, prev = plays(rows, a, b), plays(rows, pa, a)
    want = {k: (n, prev[k]) for k, n in cur.items()
            if prev[k] > 0 and n >= 25 and n - prev[k] >= 15 and n >= 2 * prev[k]}
    got = {it["subject"][1]: it for it in feed.surges(ctx(db, as_of))}
    assert set(got) == set(want) and want
    for k, (n, p) in want.items():
        assert got[k]["facts"][0]["value"] == n and got[k]["facts"][1]["value"] == p
        assert f"{n:,} times" in got[k]["text"]
        # the sparkline is the artist's exact monthly plays
        for pt in got[k]["spark"]["points"]:
            m = dt.datetime.strptime(pt["label"], "%b %Y").date()
            assert pt["value"] == plays(rows, m, feed.add_months(m, 1))[k]


def test_seasons():
    assert feed.latest_season(dt.date(2026, 12, 1)) == (dt.date(2026, 9, 1), dt.date(2026, 12, 1))
    assert feed.latest_season(dt.date(2026, 11, 30)) == (dt.date(2026, 6, 1), dt.date(2026, 9, 1))
    assert feed.latest_season(dt.date(2026, 3, 1)) == (dt.date(2025, 12, 1), dt.date(2026, 3, 1))
    assert feed.season_of(dt.date(2025, 12, 1)) == "winter 2025–26"


@pytest.mark.parametrize("as_of", [dt.date(2021, 4, 1), dt.date(2023, 7, 1), dt.date(2020, 10, 1), END])
def test_new_obsessions_match_python(db, rows, as_of):
    r = before(rows, as_of)
    month0 = dt.date(as_of.year, as_of.month, 1)
    recent = feed.add_months(month0, -feed.RECENT_MONTHS)
    first: dict[str, dt.datetime] = {}
    for x in r:
        if x[1] is not None:
            first.setdefault(x[1], x[0])
    since = plays(r, recent, as_of)
    want = {} if recent < feed.add_months(FIRST, 12) else \
        {k: since[k] for k, t in first.items() if t.date() >= recent and since[k] >= 25}
    got = {it["subject"][1]: it for it in feed.new_obsessions(ctx(db, as_of))}
    assert set(got) == set(want)
    for k, n in want.items():
        assert fact(got[k], "Plays since") == n
        assert fact(got[k], "First stream") == first[k].date()
        assert fact(got[k], "Rank") == 1 + sum(1 for v in since.values() if v > n)


@pytest.mark.parametrize("as_of", [END, dt.date(2024, 7, 1), dt.date(2025, 1, 1)])
def test_comebacks_match_python(db, rows, as_of):
    r = [x for x in before(rows, as_of) if x[3] >= 30_000 and x[1]]
    recent = dt.datetime.combine(feed.add_months(dt.date(as_of.year, as_of.month, 1), -feed.RECENT_MONTHS), dt.time())
    by = defaultdict(list)
    for x in r:
        by[x[1]].append(x[0])
    want = {}
    for artist, ts in by.items():
        gaps = [(ts[i], ts[i - 1], (ts[i].date() - ts[i - 1].date()).days) for i in range(1, len(ts))
                if ts[i] >= recent and (ts[i].date() - ts[i - 1].date()).days >= 365]
        if not gaps:
            continue
        back, last, gap = max(gaps, key=lambda g: g[2])
        n_before = sum(1 for t in ts if t < back)
        n_since = sum(1 for t in ts if t >= back)
        if n_before >= 30 and n_since >= 10:
            want[artist] = (back.date(), last.date(), gap, n_before, n_since)
    got = {it["subject"][1]: it for it in feed.comebacks(ctx(db, as_of))}
    assert set(got) == set(want) and want
    for k, (back, last, gap, nb, ns) in want.items():
        it = got[k]
        assert (fact(it, "Back on"), fact(it, "Last play before"), fact(it, "Days away"),
                fact(it, "Plays before"), fact(it, "Plays since")) == (back, last, gap, nb, ns)


def test_went_quiet_matches_python(db, rows):
    as_of = dt.date(2025, 1, 1)
    b = dt.date(2025, 1, 1)
    a = feed.add_months(b, -6)
    pa = feed.add_months(a, -12)
    prev, cur = plays(rows, pa, a), plays(rows, a, b)
    top = sorted(prev.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
    want = {k: (p, cur[k]) for k, p in top if p >= 80 and cur[k] / 6 <= 0.2 * p / 12}
    got = {it["subject"][1]: it for it in feed.went_quiet(ctx(db, as_of))}
    assert set(got) == set(want) and want
    for k, (p, n) in want.items():
        assert got[k]["facts"][0]["value"] == p and got[k]["facts"][1]["value"] == n


def runs_of(days):
    days = sorted(set(days))
    out = []
    for d in days:
        if out and (d - out[-1][1]).days == 1:
            out[-1] = [out[-1][0], d, out[-1][2] + 1]
        else:
            out.append([d, d, 1])
    return out


@pytest.mark.parametrize("as_of", [END, dt.date(2021, 6, 4), dt.date(2024, 1, 1)])
def test_daily_streak_matches_python(db, rows, as_of):
    runs = runs_of(x[0].date() for x in before(rows, as_of))
    best = max(runs, key=lambda r: (r[2], -r[0].toordinal()))
    got = {it["subject"][1]: it for it in feed.streaks(ctx(db, as_of))}
    it = got["longest"]
    assert (fact(it, "Days"), fact(it, "From"), fact(it, "To")) == (best[2], best[0], best[1])
    cur = runs[-1] if runs[-1][1] == as_of - dt.timedelta(days=1) else None
    if cur and cur is not best and cur[2] >= 14 and 1 + sum(1 for r in runs if r[2] > cur[2]) <= 10:
        assert fact(got["current"], "Days") == cur[2]
    else:
        assert "current" not in got


def test_artist_streak_matches_python(db, rows):
    by = defaultdict(set)
    for x in rows:
        if x[1]:
            by[x[1]].add(x[0].date())
    allruns = [(r[2], r[1], k, r[0]) for k, ds in by.items() for r in runs_of(ds)]
    n, end, artist, start = max(allruns, key=lambda r: (r[0], r[1]))
    it = feed.artist_streaks(ctx(db))[0]
    assert it["subject"][1] == artist and (fact(it, "Days"), fact(it, "From"), fact(it, "To")) == (n, start, end)


@pytest.mark.parametrize("as_of", [END, dt.date(2025, 1, 1), dt.date(2023, 3, 9)])
def test_on_repeat_matches_python(db, rows, as_of):
    r = before(rows, as_of)
    c = Counter((x[2], x[1], dt.date(x[0].year, x[0].month, 1)) for x in r if x[3] >= 30_000 and x[2])
    m0 = dt.date(as_of.year, as_of.month, 1)
    lm = feed.add_months(m0, -1)
    best = sorted(((n, k) for k, n in c.items() if k[2] == lm), key=lambda t: (-t[0], t[1][0]))[0]
    n, (track, artist, _) = best
    rank = 1 + sum(1 for v in c.values() if v > n)
    got = feed.on_repeat(ctx(db, as_of))
    if n < 12 or rank > 50:
        assert got == []
        return
    it = got[0]
    assert it["subject"] == ["track", artist, track]
    assert it["facts"][0]["value"] == n and fact(it, "Rank") == rank


@pytest.mark.parametrize("as_of", [END, dt.date(2025, 1, 1), dt.date(2025, 7, 1)])
def test_records_match_python(db, rows, as_of):
    r = before(rows, as_of)
    got = {it["subject"][1]: it for it in feed.records(ctx(db, as_of))}
    keyf = {"month": lambda d: dt.date(d.year, d.month, 1), "week": lambda d: d - dt.timedelta(days=d.weekday()),
            "day": lambda d: d}
    endf = {"month": lambda p: feed.add_months(p, 1), "week": lambda p: p + dt.timedelta(days=7),
            "day": lambda p: p + dt.timedelta(days=1)}
    for grain in ("month", "week", "day"):
        h = defaultdict(float)
        for x in r:
            h[keyf[grain](x[0].date())] += x[3] / 3.6e6
        periods = {p: v for p, v in h.items() if endf[grain](p) <= as_of and p >= FIRST}
        best = max(periods, key=lambda p: (periods[p], -p.toordinal()))
        earlier = {p: v for p, v in periods.items() if p < best}
        if (as_of - best).days > feed.RECORD_WINDOW_DAYS or not earlier:
            assert grain not in got
            continue
        prev = max(earlier, key=lambda p: (earlier[p], -p.toordinal()))
        it = got[grain]
        assert it["date"] == best
        assert fact(it, "Hours") == pytest.approx(periods[best], abs=0.006)
        assert fact(it, "Previous record set") == prev
        assert fact(it, "Previous record hours") == pytest.approx(earlier[prev], abs=0.006)
    assert got or as_of == END


@pytest.mark.parametrize("as_of", [dt.date(2025, 1, 1), dt.date(2022, 7, 1), END])
def test_season_change_matches_python(db, rows, as_of):
    a, b = feed.latest_season(as_of)
    pa, pb = feed.add_months(a, -12), feed.add_months(b, -12)
    lo, hi = dt.datetime.combine(a, dt.time()), dt.datetime.combine(b, dt.time())
    plo, phi = dt.datetime.combine(pa, dt.time()), dt.datetime.combine(pb, dt.time())
    cur = sum(x[3] for x in rows if lo <= x[0] < hi) / 3.6e6
    prev = sum(x[3] for x in rows if plo <= x[0] < phi) / 3.6e6
    pct = 100 * (cur / prev - 1)
    got = feed.season_change(ctx(db, as_of))
    if abs(pct) < 15:
        assert got == []
        return
    it = got[0]
    assert it["facts"][0]["value"] == pytest.approx(cur, abs=0.006)
    assert it["facts"][1]["value"] == pytest.approx(prev, abs=0.006)
    assert it["facts"][2]["value"] == f"{pct:+.1f}%"


@pytest.mark.parametrize("as_of", [END, dt.date(2025, 1, 1)])
def test_milestones_match_python(db, rows, as_of):
    r = [x for x in before(rows, as_of) if x[3] >= 30_000]
    since = dt.datetime.combine(as_of - dt.timedelta(days=90), dt.time())
    got = {tuple(it["subject"]): it for it in feed.milestones(ctx(db, as_of))}
    total = [(k, r[k - 1][0]) for k in feed.PLAY_MILESTONES if k <= len(r) and r[k - 1][0] >= since]
    if total:
        k, t = total[-1]
        assert fact(got[("milestone", "plays")], "Play number") == k
        assert fact(got[("milestone", "plays")], "Date") == t.date()
    else:
        assert ("milestone", "plays") not in got
    by = defaultdict(list)
    for x in r:
        if x[1]:
            by[x[1]].append(x[0])
    want = {}
    for artist, ts in by.items():
        hit = [(k, ts[k - 1]) for k in feed.ARTIST_MILESTONES if k <= len(ts) and ts[k - 1] >= since]
        if hit:
            want[artist] = (hit[-1][0], hit[-1][1].date(), ts[0].date())
    got_a = {k[1]: v for k, v in got.items() if k[0] == "artist"}
    assert set(got_a) == set(want)
    for a, (k, d, first) in want.items():
        assert (fact(got_a[a], "Play number"), fact(got_a[a], "Date"), fact(got_a[a], "First play")) == (k, d, first)


# --------------------------------------------------------------------------- genres (optional MusicBrainz data)

@pytest.fixture(scope="module")
def gdb(sample_dir, rows):
    """A copy of the sample with made-up genres: artists rising lately get 'risewave', the rest 'steadycore'."""
    d = Database(":memory:")
    assert import_paths(d, [sample_dir]).status == "ok"
    b = dt.date(2026, 12, 1)
    a = feed.add_months(b, -6)
    pa = feed.add_months(a, -12)
    cur, prev = plays(rows, a, b), plays(rows, pa, a)
    genres = {}
    for artist in {x[1] for x in rows if x[1]}:
        rising = cur[artist] / 6 > prev[artist] / 12 * 1.5
        genres[artist] = ["risewave" if rising else "steadycore", "pop"]
    for artist, gs in genres.items():
        for i, g in enumerate(gs, 1):
            d.execute("INSERT INTO artist_genres VALUES (?, ?, ?, ?)", [artist.lower(), g, 10 - i, i])
    d.genres = genres
    return d


def test_genre_shift_matches_python(gdb, rows):
    b = dt.date(2026, 12, 1)
    a = feed.add_months(b, -6)
    pa = feed.add_months(a, -12)
    cur, prev = plays(rows, a, b, key=lambda x: 1), plays(rows, pa, a, key=lambda x: 1)
    gc, gp = Counter(), Counter()
    for x in rows:
        if x[3] < 30_000 or not x[1]:
            continue
        d = x[0].date()
        for g in gdb.genres[x[1]]:
            if a <= d < b:
                gc[g] += 1
            elif pa <= d < a:
                gp[g] += 1
    want = {}
    for g in set(gc) | set(gp):
        s1, s0 = 100 * gc[g] / cur[1], 100 * gp[g] / prev[1]
        if abs(s1 - s0) >= 5 and (gc[g] >= 20 or gp[g] >= 20):
            want[g] = (s1, s0, gc[g], gp[g])
    got = {it["subject"][1]: it for it in feed.genre_shifts(feed.Context(gdb, END, FIRST))}
    assert "risewave" in want and set(got) <= set(want) and got
    for g, it in got.items():
        s1, s0, n1, n0 = want[g]
        assert [f["value"] for f in it["facts"]] == [f"{s1:.1f}%", f"{s0:.1f}%", n1, n0]


def test_no_genres_no_genre_findings(db):
    assert feed.genre_shifts(ctx(db)) == []


# --------------------------------------------------------------------------- the feed as a whole

def test_feed_as_of_ignores_later_plays(db, sample_dir, raw_rows, tmp_path):
    """The feed for a past day equals the feed of a library that only ever had plays before that day."""
    as_of = dt.date(2024, 7, 1)
    cut = [r for r in raw_rows if local_start(r) < dt.datetime.combine(as_of, dt.time())]
    (tmp_path / "Streaming_History_Audio_cut.json").write_text(json.dumps(cut), encoding="utf-8")
    small = Database(":memory:")
    assert import_paths(small, [tmp_path]).status == "ok"
    assert data_bounds(small)[1] <= as_of
    full = feed.feed(db, as_of)["items"]
    only = feed.feed(small, as_of)["items"]
    assert full and [x["id"] for x in full] == [x["id"] for x in only]
    assert [x["facts"] for x in full] == [x["facts"] for x in only]
    assert all(x["date"] < as_of for x in full)


def test_feed_ranking_rules(db):
    f = feed.feed(db)
    items = f["items"]
    assert 8 <= len(items) <= feed.MAX_ITEMS
    subjects = [tuple(x["subject"]) for x in items]
    assert len(subjects) == len(set(subjects))
    kinds = Counter(x["kind"] for x in items)
    assert max(kinds.values()) <= feed.MAX_PER_KIND and len(kinds) >= 4
    assert items[0]["score"] == max(x["score"] for x in items)
    assert f["as_of"] == END - dt.timedelta(days=1)


def test_feed_empty_library():
    assert feed.feed(Database(":memory:")) == {"empty": True, "items": []}


# --------------------------------------------------------------------------- API and chart links

@pytest.fixture(scope="module")
def client(db):
    api.state.db = db
    api.state.index = None
    return TestClient(api.app)


@pytest.mark.parametrize("as_of", [None, "2025-01-01", "2022-07-15"])
def test_api_links_open_the_right_chart(client, db, as_of):
    res = client.get("/api/insights", params={"as_of": as_of} if as_of else {}).json()
    items = res["items"]
    assert items
    index = grammar.EntityIndex.build(db)
    asks = 0
    for it in items:
        assert it["how"] and it["links"]
        if it["chart_spec"]:
            q = client.post("/api/query", json={"spec": it["chart_spec"]}).json()
            assert q["error"] is None and q["result"]["rows"], it["id"]
        if it["ask"]:
            asks += 1
            a = client.post("/api/ask", json={"text": it["ask"]}).json()
            assert a["spec"] is not None
            spec = {k: (dt.date.fromisoformat(v) if k.startswith("date_") and v else v) for k, v in it["chart_spec"].items()}
            assert feed.same_question(spec, grammar.parse(it["ask"], index, data_bounds(db), None).spec)
            assert q["result"]["rows"] == client.post("/api/query", json={"spec": a["spec"]}).json()["result"]["rows"]
    assert asks >= len([x for x in items if x["chart_spec"]]) // 2


def test_api_sparks_agree_with_chart(client):
    """Where a finding has both, its sparkline equals its chart, month by month."""
    for it in client.get("/api/insights").json()["items"]:
        if not (it["spark"] and it["chart_spec"]) or it["chart_spec"]["time_grain"] != "month":
            continue
        rows = client.post("/api/query", json={"spec": it["chart_spec"]}).json()["result"]["rows"]
        chart = {r[0][:7]: r[1] for r in rows}
        for pt in it["spark"]["points"]:
            key = dt.datetime.strptime(pt["label"], "%b %Y").strftime("%Y-%m")
            assert chart.get(key, 0) == pytest.approx(pt["value"]), (it["id"], key)
