"""Integration tests for Phase 7 authenticated Web Dashboard API."""

from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager


def test_dashboard_api_requires_auth_and_displays_real_state() -> None:
    auth = SessionAuthManager(initial_token="dash-secret-token")
    app = create_app(auth_manager=auth)
    client = TestClient(app)

    # Unauthenticated access rejected
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/emergency-stop").status_code == 401

    headers = {"Authorization": "Bearer dash-secret-token"}

    # Real initial state: 0 fake devices, dry_run mode
    state_res = client.get("/api/state", headers=headers)
    assert state_res.status_code == 200
    data = state_res.json()
    assert data["devices"] == []
    assert data["execution_mode"] == "dry_run"

    # Submit task -> appears in real backend state -> emergency stop interrupts it
    task_res = client.post("/api/tasks", json={"prompt": "Inspect window"}, headers=headers)
    assert task_res.status_code == 200
    task_id = task_res.json()["task_id"]

    stop_res = client.post("/api/emergency-stop", headers=headers)
    assert stop_res.status_code == 200
    assert task_id in stop_res.json()["interrupted_tasks"]
