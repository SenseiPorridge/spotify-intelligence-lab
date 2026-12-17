"""On-device AI bridge: the model's form is checked and resolved by code (no model needed for these tests)."""
import datetime as dt

import pytest

from sil import ai_bridge, api
from sil.engine import data_bounds
from sil.grammar import EntityIndex


@pytest.fixture(scope="module")
def ctx(db):
    return EntityIndex.build(db), data_bounds(db)


def spec(ctx, **form):
    return ai_bridge.form_to_spec(ai_bridge.blank_form() | form, ctx[0], ctx[1])


def test_names_and_period_resolved_by_code(ctx):
    s, unknown = spec(ctx, artists=["muse", "the 1975"], time_grain="month", period="last four years")
    assert unknown == [] and s.artists == ["Muse", "The 1975"] and s.time_grain == "month"
    assert (s.date_from, s.date_to) == (dt.date(2022, 12, 1), dt.date(2026, 12, 1))


def test_track_paired_with_artist(ctx):
    s, unknown = spec(ctx, measure="plays", tracks=["Robbers"], artists=["The 1975"])
    assert unknown == [] and s.tracks == ["Robbers — The 1975"] and s.artists == []


def test_invented_names_are_reported_not_used(ctx):
    s, unknown = spec(ctx, split_by="track", tracks=["Bohemian Rhapsody Live At Mars"], artists=["Nobody Real"])
    assert s.tracks == [] and s.artists == [] and set(unknown) == {"Bohemian Rhapsody Live At Mars", "Nobody Real"}


def test_ranking_defaults(ctx):
    s, _ = spec(ctx, split_by="artist", top_n=0, weekdays=["friday"], part_of_day="night")
    assert s.top_n == 10 and s.weekdays == [5] and s.hours == [22, 23, 0, 1, 2, 3, 4]


def test_ask_uses_ai_only_when_rules_fail(db, monkeypatch):
    from fastapi.testclient import TestClient
    api.state.db, api.state.index = db, None
    calls = []
    monkeypatch.setenv("SIL_AI_MODEL", "test-model")
    monkeypatch.setattr(ai_bridge, "ollama_form", lambda q, *a, **k: calls.append(q) or (
        ai_bridge.blank_form() | {"split_by": "track", "top_n": 1, "measure": "plays", "period": "2023"}))
    c = TestClient(api.app)
    r = c.post("/api/ask", json={"text": "top 10 songs in 2023"}).json()
    assert calls == [] and not r.get("ai_note")
    r = c.post("/api/ask", json={"text": "what was my most-played tune back in 2023?"}).json()
    assert calls and r["ai_note"] and r["spec"]["split_by"] == "track" and r["spec"]["top_n"] == 1


def test_ask_falls_back_when_runtime_missing(db, monkeypatch):
    from fastapi.testclient import TestClient
    api.state.db, api.state.index = db, None
    monkeypatch.setenv("SIL_AI_MODEL", "test-model")
    monkeypatch.setenv("SIL_AI_HOST", "http://127.0.0.1:9")   # nothing listens here
    r = TestClient(api.app).post("/api/ask", json={"text": "what was my most-played tune back in 2023?"}).json()
    assert not r.get("ai_note") and r["warning"]   # the rules' answer, with its usual warning
