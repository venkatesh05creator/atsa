"""Unit/integration tests for Phase D execution mode guard and emergency-stop reset."""

from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager


def test_mode_toggle_requires_confirmation_and_emergency_stop_resets() -> None:
    auth = SessionAuthManager(initial_token="phase-d-token")
    app = create_app(auth_manager=auth)
    client = TestClient(app)
    headers = {"Authorization": "Bearer phase-d-token"}

    # Defaults to dry_run
    assert client.get("/api/state", headers=headers).json()["execution_mode"] == "dry_run"

    # Enabling live without confirmed=true is rejected
    bad = client.post("/api/mode", json={"execution_mode": "live", "confirmed": False}, headers=headers)
    assert bad.status_code == 400

    # Enabling live with confirmed=true succeeds
    ok = client.post("/api/mode", json={"execution_mode": "live", "confirmed": True}, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["execution_mode"] == "live"
    assert client.get("/api/state", headers=headers).json()["execution_mode"] == "live"

    # Enable screen capture, then verify EMERGENCY STOP resets both
    client.post("/api/screen/permission", json={"authorized": True}, headers=headers)
    stop = client.post("/api/emergency-stop", headers=headers)
    assert stop.status_code == 200

    st = client.get("/api/state", headers=headers).json()
    assert st["execution_mode"] == "dry_run"
    assert st["screen_capture_authorized"] is False
