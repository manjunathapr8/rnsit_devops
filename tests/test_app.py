"""Unit tests for CampusPulse — run locally or in GitHub Actions with `pytest`."""

import pytest

from app.main import create_app


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_home_page_loads(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"CampusPulse" in res.data
    assert b"DevOps Flashcards" in res.data


def test_api_info_returns_metadata(client):
    res = client.get("/api/info")
    assert res.status_code == 200
    data = res.get_json()
    assert data["app"] == "CampusPulse"
    assert "version" in data
    assert "environment" in data
    assert "hostname" in data
    assert data["tips_count"] >= 1


def test_api_tip_random_and_filtered(client):
    res = client.get("/api/tip")
    assert res.status_code == 200
    tip = res.get_json()
    assert {"id", "topic", "term", "analogy"}.issubset(tip.keys())

    docker_res = client.get("/api/tip?topic=Docker")
    assert docker_res.status_code == 200
    assert docker_res.get_json()["topic"] == "Docker"

    bad_res = client.get("/api/tip?topic=nonexistent")
    assert bad_res.status_code == 404


def test_poll_voting_and_validation(client):
    vote_res = client.post("/api/votes", json={"option": "awesome"})
    assert vote_res.status_code == 200
    data = vote_res.get_json()
    assert data["votes"]["awesome"] == 1
    assert data["total"] == 1

    bad_res = client.post("/api/votes", json={"option": "invalid_choice"})
    assert bad_res.status_code == 400
    assert "error" in bad_res.get_json()


def test_notes_post_and_validation(client):
    post_res = client.post(
        "/api/notes",
        json={"author": "RNSIT Student", "message": "Docker finally makes sense!"},
    )
    assert post_res.status_code == 201
    data = post_res.get_json()
    assert data["note"]["author"] == "RNSIT Student"
    assert data["notes"][0]["message"] == "Docker finally makes sense!"

    empty_res = client.post("/api/notes", json={"author": "Test", "message": "   "})
    assert empty_res.status_code == 400

    long_res = client.post("/api/notes", json={"author": "Test", "message": "x" * 200})
    assert long_res.status_code == 400


def test_health_and_readiness_probes(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "healthy"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.get_json()["status"] == "ready"


def test_metrics_endpoint_exposes_prometheus_metrics(client):
    # Trigger one tip & one vote so custom counters appear
    client.get("/api/tip")
    client.post("/api/votes", json={"option": "learning"})

    res = client.get("/metrics")
    assert res.status_code == 200
    body = res.data.decode("utf-8")
    assert "campuspulse_http_requests_total" in body
    assert "campuspulse_votes_total" in body
    assert "campuspulse_tips_served_total" in body
