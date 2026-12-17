import pytest
from fastapi.testclient import TestClient

from sil import api


@pytest.fixture(scope="module")
def client(db):
    api.state.db = db
    api.state.index = None
    return TestClient(api.app)


def test_status(client):
    assert client.get("/api/status").json()["plays"] == 131_932


def test_ask_and_follow_up(client):
    a = client.post("/api/ask", json={"text": "monthly hours for my top 6 artists over the last 4 years"}).json()
    assert a["result"]["view"] == "line" and len(a["result"]["series"]) == 6 and len(a["result"]["rows"]) == 48
    b = client.post("/api/ask", json={"text": "only weekends", "previous": a["spec"]}).json()
    assert b["is_followup"] and b["spec"]["weekdays"] == [6, 7]


def test_edit_via_query(client):
    a = client.post("/api/ask", json={"text": "top 5 artists"}).json()
    spec = a["spec"] | {"top_n": 3}
    b = client.post("/api/query", json={"spec": spec}).json()
    assert len(b["result"]["rows"]) == 3


def test_dashboard_and_quality(client, manifest):
    d = client.get("/api/dashboard").json()
    assert d["headline"]["artists"] == len(manifest["artists"]) and len(d["top_artists"]) == 10
    q = client.get("/api/quality").json()
    gaps = {(g["gap_from"], g["gap_to"]) for g in q["gaps"]}
    for a, b in manifest["planted_gaps"]:
        assert (a, b) in gaps


def test_entities(client):
    assert client.get("/api/entities?q=cavet").json()[0]["name"] == "Cavetown"


def test_pages_and_saved_api(client):
    assert client.get("/api/artist", params={"name": "Muse"}).json()["artist"] == "Muse"
    assert client.get("/api/artist", params={"name": "Nobody"}).status_code == 404
    assert client.get("/api/track", params={"artist": "Muse", "track": "Pressure"}).status_code == 200
    a = client.post("/api/ask", json={"text": "top 5 songs"}).json()
    assert a["result"]["entities"][0]["kind"] == "track"
    sid = client.post("/api/saved", json={"title": "Top songs", "question": "top 5 songs", "spec": a["spec"]}).json()["id"]
    assert client.patch(f"/api/saved/{sid}", json={"pinned": True}).json()["ok"]
    assert [s for s in client.get("/api/saved").json() if s["id"] == sid][0]["pinned"]
    client.delete(f"/api/saved/{sid}")
    assert not [s for s in client.get("/api/saved").json() if s["id"] == sid]


def test_backup_download_rejects_bad_names(client):
    r = client.get("/api/backups/..%2Fsil.duckdb")
    assert r.headers.get("content-type") != "application/zip"
    assert client.get("/api/backups/sil-backup-x.zip").status_code == 404
