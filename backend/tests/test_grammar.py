import datetime as dt

import pytest

from sil.engine import data_bounds
from sil.grammar import EntityIndex, parse

SIX = ["Lunar Cathedrals", "Lunar Mountains", "Nadia Delacroix", "Tidal Engines", "Golden Cartographers", "Ivy Okafor"]


@pytest.fixture(scope="module")
def ctx(db):
    return EntityIndex.build(db), data_bounds(db)


def p(ctx, text, previous=None):
    return parse(text, ctx[0], ctx[1], previous)


def test_acceptance_question(ctx):
    r = p(ctx, "monthly listening hours for Lunar Cathedrals, Lunar Mountains, Nadia Delacroix, Tidal Engines, "
               "Golden Cartographers and Ivy Okafor over the last four years")
    s = r.spec
    assert r.error is None and r.unknown == []
    assert s.measure == "hours" and s.time_grain == "month" and s.artists == SIX
    assert (s.date_from, s.date_to) == (dt.date(2022, 12, 1), dt.date(2026, 12, 1))


@pytest.mark.parametrize("text, expect", [
    ("monthly hours for my top 6 artists over the last 4 years", dict(time_grain="month", top_n=6, split_by="artist")),
    ("top 10 songs in 2023", dict(split_by="track", top_n=10, date_from=dt.date(2023, 1, 1), date_to=dt.date(2024, 1, 1))),
    ("who did I listen to most last year", dict(split_by="artist", top_n=1, date_from=dt.date(2025, 1, 1))),
    ("when do I listen?", dict(time_grain="hour", split_by="weekday")),
    ("how many hours did I listen in 2024", dict(measure="hours", time_grain=None, split_by=None)),
    ("how many different artists per year", dict(measure="artists", time_grain="year")),
    ("skip rate by month in 2025", dict(measure="skip_rate", time_grain="month")),
    ("hours by hour of day on weekends", dict(time_grain="hour", weekdays=[6, 7])),
    ("listening by day of week", dict(time_grain="weekday")),
    ("weekly minutes from jan 2024 to jun 2024", dict(measure="minutes", time_grain="week",
                                                      date_from=dt.date(2024, 1, 1), date_to=dt.date(2024, 7, 1))),
    ("most played albums since March 2025", dict(split_by="album", measure="plays", date_from=dt.date(2025, 3, 1), date_to=None)),
    ("my favourite podcasts", dict(split_by="show", media="podcast")),
    ("plays in spain", dict(measure="plays", countries=["ES"])),
    ("top 5 tracks of all time excluding skips", dict(top_n=5, exclude_skipped=True, date_from=None)),
    ("cumulative hours by month", dict(cumulative=True, time_grain="month")),
    ("top artists in the evening", dict(split_by="artist", hours=list(range(17, 22)))),
    ("top artist in summer 2022", dict(top_n=1, date_from=dt.date(2022, 6, 1), date_to=dt.date(2022, 9, 1))),
    ("Lunar Cathedrals", dict(artists=["Lunar Cathedrals"], time_grain="month")),
])
def test_patterns(ctx, text, expect):
    r = p(ctx, text)
    assert r.spec is not None, r.error
    for k, v in expect.items():
        assert getattr(r.spec, k) == v, (text, k, getattr(r.spec, k))
    assert r.unknown == [], (text, r.unknown)


def test_track_by_artist(ctx):
    s = p(ctx, "Kingdom by Lunar Mountains plays per month").spec
    assert s.tracks == ["Kingdom — Lunar Mountains"] and s.artists == []


def test_unknown_name_is_reported_not_ignored(ctx):
    r = p(ctx, "Radiohead monthly hours")
    assert "radiohead" in r.unknown
    assert r.error and "radiohead" in r.error


def test_typo_gets_a_suggestion(ctx):
    r = p(ctx, "Lunar Catherdals monthly")
    assert "Lunar Cathedrals" in r.suggestions


def test_nonsense_is_refused(ctx):
    r = p(ctx, "what's the weather")
    assert r.spec is None and r.error


def test_follow_ups(ctx):
    s = p(ctx, "monthly hours for Lunar Cathedrals and Tidal Engines over the last 4 years").spec
    s2 = p(ctx, "only weekends", s)
    assert s2.is_followup and s2.spec.weekdays == [6, 7] and s2.spec.artists == s.artists
    s3 = p(ctx, "as a percentage", s2.spec).spec
    assert s3.percent and s3.weekdays == [6, 7]
    s4 = p(ctx, "add Ivy Okafor", s3).spec
    assert s4.artists == ["Lunar Cathedrals", "Tidal Engines", "Ivy Okafor"]
    s5 = p(ctx, "remove Tidal Engines", s4).spec
    assert s5.artists == ["Lunar Cathedrals", "Ivy Okafor"]
    s6 = p(ctx, "what about 2021", s5).spec
    assert s6.date_from == dt.date(2021, 1, 1) and s6.artists == s5.artists
    s7 = p(ctx, "by year instead", s6).spec
    assert s7.time_grain == "year" and s7.artists == s5.artists
    s8 = p(ctx, "in plays", s7).spec
    assert s8.measure == "plays"
    s9 = p(ctx, "top 3 instead", s8).spec
    assert s9.top_n == 3 and s9.artists == []


def test_new_question_after_previous_is_not_merged(ctx):
    s = p(ctx, "monthly hours for Lunar Cathedrals").spec
    r = p(ctx, "top 10 songs in 2023", s)
    assert not r.is_followup and r.spec.artists == []
