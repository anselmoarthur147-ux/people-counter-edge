import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from people_counter.api import create_app
from people_counter.counter import Direction
from people_counter.status import RuntimeStatus


@pytest.fixture
def status():
    return RuntimeStatus()


@pytest.fixture
def client(storage, status):
    return TestClient(create_app(storage, status, "cam"))


def test_health_is_degraded_without_frames(client):
    body = client.get("/health").json()
    assert body["status"] == "degraded"
    assert body["last_frame_age_s"] is None


def test_health_ok_with_recent_frame(client, status):
    status.camera_connected = True
    status.last_frame_at = time.time()
    status.frames_processed = 42
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["frames_processed"] == 42


def test_health_degraded_when_frames_are_stale(client, status):
    status.camera_connected = True
    status.last_frame_at = time.time() - 120
    assert client.get("/health").json()["status"] == "degraded"


def test_counts_today(client, storage, status):
    now = time.time()
    for _ in range(3):
        storage.add_event("cam", Direction.ENTRY, now)
    storage.add_event("cam", Direction.EXIT, now)
    status.people_in_view = 2
    assert client.get("/counts/today").json() == {
        "camera_id": "cam",
        "entries": 3,
        "exits": 1,
        "occupancy": 2,
        "people_in_view": 2,
    }


def test_counts_series(client, storage):
    start = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    storage.add_event("cam", Direction.ENTRY, start.timestamp() + 600)
    storage.add_event("cam", Direction.EXIT, start.timestamp() + 4000)
    params = {"start": start.isoformat(), "end": "2026-11-28T14:00:00+00:00", "granularity": "hour"}
    body = client.get("/counts", params=params).json()
    assert [(p["entries"], p["exits"]) for p in body] == [(1, 0), (0, 1)]
    assert body[0]["start"].startswith("2026-11-28T12:00:00")


def test_counts_rejects_inverted_period(client):
    params = {"start": "2026-11-28T14:00:00+00:00", "end": "2026-11-28T12:00:00+00:00"}
    assert client.get("/counts", params=params).status_code == 422


def test_counts_rejects_unknown_granularity(client):
    params = {
        "start": "2026-11-28T12:00:00+00:00",
        "end": "2026-11-28T14:00:00+00:00",
        "granularity": "second",
    }
    assert client.get("/counts", params=params).status_code == 422


def test_api_key_protects_counts_but_not_health(storage, status):
    client = TestClient(create_app(storage, status, "cam", api_key="segredo"))
    assert client.get("/health").status_code == 200
    assert client.get("/counts/today").status_code == 401
    assert client.get("/counts/today", headers={"X-API-Key": "errada"}).status_code == 401
    assert client.get("/counts/today", headers={"X-API-Key": "segredo"}).status_code == 200


def test_no_endpoint_serves_images(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    assert paths == {"/health", "/counts/today", "/counts"}
