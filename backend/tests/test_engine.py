"""Every engine answer is checked against a plain-Python calculation over the raw JSON."""

import datetime as dt
from collections import Counter, defaultdict

import pytest

from conftest import local_start
from sil.engine import QueryError, run
from sil.spec import QuerySpec as Q

SIX = ["Lunar Cathedrals", "Lunar Mountains", "Nadia Delacroix", "Tidal Engines", "Golden Cartographers", "Ivy Okafor"]


def music(raw):
    return [r for r in raw if r["master_metadata_track_name"]]


def test_acceptance_six_bands_monthly_over_four_years(db, raw_rows):
    """The Phase 1 acceptance question: monthly listening hours for six bands over four years."""
    start, end = dt.date(2022, 12, 1), dt.date(2026, 12, 1)
    r = run(db, Q(time_grain="month", artists=SIX, date_from=start, date_to=end))
    assert r.view == "line"
    assert r.series == SIX
    assert len(r.rows) == 48
    ref = defaultdict(float)
    for row in music(raw_rows):
        t = local_start(row)
        if row["master_metadata_album_artist_name"] in SIX and start <= t.date() < end:
            ref[(dt.date(t.year, t.month, 1), row["master_metadata_album_artist_name"])] += row["ms_played"] / 3.6e6
    for out in r.rows:
        for i, artist in enumerate(SIX):
            assert out[i + 1] == pytest.approx(ref.get((out[0], artist), 0.0), abs=1e-9)


def test_total_hours_and_plays(db, raw_rows):
    m = music(raw_rows)
    assert run(db, Q()).total == pytest.approx(sum(r["ms_played"] for r in m) / 3.6e6)
    assert run(db, Q(measure="plays")).total == sum(1 for r in m if r["ms_played"] >= 30000)
    assert run(db, Q(measure="streams")).total == len(m)
    assert run(db, Q(measure="artists")).total == len({r["master_metadata_album_artist_name"] for r in m})


def test_top_artists_ranking(db, raw_rows):
    c = Counter()
    for r in music(raw_rows):
        c[r["master_metadata_album_artist_name"]] += r["ms_played"]
    ref = [a for a, _ in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:10]]
    got = run(db, Q(split_by="artist", top_n=10))
    assert [row[1] for row in got.rows] == ref
    assert got.rows[0][2] == pytest.approx(c[ref[0]] / 3.6e6)


def test_top_tracks_by_plays_in_a_year(db, raw_rows):
    c = Counter()
    for r in music(raw_rows):
        if local_start(r).year == 2023 and r["ms_played"] >= 30000:
            c[f"{r['master_metadata_track_name']} — {r['master_metadata_album_artist_name']}"] += 1
    ref = sorted(c.items(), key=lambda x: (-x[1], x[0]))[:5]
    got = run(db, Q(measure="plays", split_by="track", top_n=5, date_from=dt.date(2023, 1, 1), date_to=dt.date(2024, 1, 1)))
    assert [(row[1], row[2]) for row in got.rows] == ref


def test_heatmap_cells_add_up(db, raw_rows):
    r = run(db, Q(time_grain="hour", split_by="weekday"))
    assert r.view == "heatmap" and len(r.rows) == 24 and len(r.series) == 7
    cells = defaultdict(float)
    for row in music(raw_rows):
        t = local_start(row)
        cells[(t.hour, t.isoweekday())] += row["ms_played"] / 3.6e6
    for out in r.rows:
        for d in range(7):
            assert out[d + 1] == pytest.approx(cells.get((out[0], d + 1), 0.0), abs=1e-9)


def test_weekend_filter(db, raw_rows):
    ref = sum(r["ms_played"] for r in music(raw_rows) if local_start(r).isoweekday() >= 6) / 3.6e6
    assert run(db, Q(weekdays=[6, 7])).total == pytest.approx(ref)


def test_percentages_are_share_of_each_month(db):
    r = run(db, Q(time_grain="year", artists=SIX, percent=True))
    whole = run(db, Q(time_grain="year", artists=SIX))
    totals = {row[0]: row[1] for row in run(db, Q(time_grain="year")).rows}
    for p, w in zip(r.rows, whole.rows):
        for i in range(1, 7):
            assert p[i] == pytest.approx(100 * w[i] / totals[w[0]])


def test_top_n_series_without_names(db):
    r = run(db, Q(time_grain="year", top_n=3))
    top3 = [row[1] for row in run(db, Q(split_by="artist", top_n=3)).rows]
    assert r.series == top3


def test_months_with_no_listening_are_zero_not_missing(db, manifest):
    # Planted gap 10-23 Aug 2020: the daily series must include those days as zeros.
    r = run(db, Q(time_grain="day", date_from=dt.date(2020, 8, 5), date_to=dt.date(2020, 8, 30)))
    assert len(r.rows) == 25
    zeros = [row[0] for row in r.rows if row[1] == 0]
    assert dt.date(2020, 8, 10) in zeros and dt.date(2020, 8, 23) in zeros
    assert len(zeros) >= 14


def test_cumulative_ends_at_total(db):
    r = run(db, Q(time_grain="year", cumulative=True))
    assert r.rows[-1][1] == pytest.approx(run(db, Q()).total)


def test_country_filter_matches_planted_trip(db, raw_rows):
    ref = sum(1 for r in music(raw_rows) if r["conn_country"] == "ES" and r["ms_played"] >= 30000)
    assert run(db, Q(measure="plays", countries=["ES"])).total == ref > 0


def test_podcasts(db, raw_rows):
    c = Counter()
    for r in raw_rows:
        if r["episode_show_name"]:
            c[r["episode_show_name"]] += r["ms_played"]
    got = run(db, Q(media="podcast", split_by="show"))
    assert got.rows[0][1] == c.most_common(1)[0][0]


def test_invalid_combinations_are_refused(db):
    with pytest.raises(QueryError):
        run(db, Q(measure="skip_rate", percent=True))
    with pytest.raises(QueryError):
        run(db, Q(date_from=dt.date(2024, 1, 1), date_to=dt.date(2023, 1, 1)))


def test_names_are_parameters_not_sql(db):
    r = run(db, Q(artists=["x'); DROP TABLE plays; --"]))
    assert r.total == 0
    assert db.play_count() == 131_221


def test_response_speed(db):
    import time
    t = time.perf_counter()
    run(db, Q(time_grain="month", artists=SIX))
    assert time.perf_counter() - t < 0.5
