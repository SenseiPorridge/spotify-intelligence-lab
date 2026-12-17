"""Month and week recaps, checked against plain-Python sums over the raw sample files."""

import datetime as dt
from collections import Counter, defaultdict

import pytest

from conftest import local_start
from sil import charts
from sil.period_recap import parse_period, period_recap


def music(raw_rows):
    return [r for r in raw_rows if r.get("master_metadata_track_name")]


def in_range(raw_rows, a, b):
    return [r for r in music(raw_rows) if a <= local_start(r).date() < b]


def busy_period(raw_rows, kind):
    c = Counter()
    for r in music(raw_rows):
        d = local_start(r).date()
        c[d.strftime("%Y-%m") if kind == "month" else "%d-W%02d" % d.isocalendar()[:2]] += r["ms_played"]
    return c.most_common(1)[0][0]


@pytest.mark.parametrize("kind", ["month", "week"])
def test_headline_and_tops(db, raw_rows, kind):
    key = busy_period(raw_rows, kind)
    rc = period_recap(db, kind, key)
    a, b, canon = parse_period(kind, key, dt.date(2000, 1, 1))
    assert canon == key == rc["key"]
    rows = in_range(raw_rows, a, b)
    h = rc["headline"]
    assert h["hours"] == pytest.approx(sum(r["ms_played"] for r in rows) / 3.6e6)
    assert h["plays"] == sum(1 for r in rows if r["ms_played"] >= 30000)
    assert h["artists"] == len({r["master_metadata_album_artist_name"] for r in rows})
    assert h["active_days"] == len({local_start(r).date() for r in rows})
    plays = Counter(r["master_metadata_album_artist_name"] for r in rows if r["ms_played"] >= 30000)
    assert rc["top_artists"][0]["plays"] == plays.most_common(1)[0][1]
    assert [x["plays"] for x in rc["top_artists"]] == sorted((x["plays"] for x in rc["top_artists"]), reverse=True)
    # per-day breakdown sums to the headline, with a zero-filled day for every date
    assert len(rc["days"]) == (b - a).days
    assert sum(x["hours"] for x in rc["days"]) == pytest.approx(h["hours"])
    assert sum(x["plays"] for x in rc["days"]) == h["plays"]
    per_day = defaultdict(int)
    for r in rows:
        per_day[local_start(r).date()] += r["ms_played"]
    best = max(per_day.items(), key=lambda kv: (kv[1], -kv[0].toordinal()))
    assert rc["busiest_day"]["day"] == best[0]


@pytest.mark.parametrize("kind", ["month", "week"])
def test_previous_period_and_navigation(db, raw_rows, kind):
    key = busy_period(raw_rows, kind)
    rc = period_recap(db, kind, key)
    pa, pb, pkey = parse_period(kind, None, parse_period(kind, key, dt.date(2000, 1, 1))[0] - dt.timedelta(days=1))
    prev = in_range(raw_rows, pa, pb)
    if rc["previous"]:
        assert rc["previous"]["key"] == pkey == rc["prev_key"]
        assert rc["previous"]["hours"] == pytest.approx(sum(r["ms_played"] for r in prev) / 3.6e6)
    # stepping to the next period and back lands on the same one
    if rc["next_key"]:
        assert period_recap(db, kind, rc["next_key"])["prev_key"] == key


def test_default_is_latest_period(db, raw_rows):
    last = max(local_start(r) for r in music(raw_rows)).date()
    assert period_recap(db, "month")["key"] == last.strftime("%Y-%m")
    assert period_recap(db, "week")["key"] == "%d-W%02d" % last.isocalendar()[:2]
    assert period_recap(db, "month")["next_key"] is None


def test_week_is_monday_to_sunday():
    a, b, key = parse_period("week", "2025-W10", dt.date(2000, 1, 1))
    assert a == dt.date(2025, 3, 3) and a.isoweekday() == 1 and (b - a).days == 7 and key == "2025-W10"
    a, b, _ = parse_period("month", "2024-02", dt.date(2000, 1, 1))
    assert (b - a).days == 29


def test_bad_input(db):
    for kind, key in [("year", None), ("month", "March"), ("week", "2025-10"), ("month", "1999-01")]:
        with pytest.raises(charts.BadRequest):
            period_recap(db, kind, key)


def test_api(db):
    from fastapi.testclient import TestClient
    from sil import api
    api.state.db = db
    api.state.index = None
    c = TestClient(api.app)
    assert c.get("/api/recap/period", params={"kind": "month"}).json()["kind"] == "month"
    assert c.get("/api/recap/period", params={"kind": "week", "key": "bad"}).status_code == 400
