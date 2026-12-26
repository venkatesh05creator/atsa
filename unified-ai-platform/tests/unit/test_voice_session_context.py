"""Unit tests for multi-turn VoiceSessionContext and hands-free voice confirm/cancel."""

from __future__ import annotations

from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from brain.skills.session_context import classify_voice_control


def test_classify_voice_control_phrases() -> None:
    assert classify_voice_control("stop listening") == "stop"
    assert classify_voice_control("Send that message!") == "confirm"
    assert classify_voice_control("confirm send") == "confirm"
    assert classify_voice_control("cancel") == "cancel"
    assert classify_voice_control("never mind") == "cancel"
    assert classify_voice_control("open youtube") is None


def test_multiturn_voice_whatsapp_draft_and_confirm() -> None:
    opened_urls: list[str] = []
    auth = SessionAuthManager(initial_token="voice-tok")
    app = create_app(auth_manager=auth)
    app.state.skills_dispatcher._open_url = lambda u: opened_urls.append(u)
    client = TestClient(app)
    headers = {"Authorization": "Bearer voice-tok"}

    # Turn 1: open whatsapp -> sets active_app
    r1 = client.post("/api/agent/run", json={"goal": "open whatsapp"}, headers=headers)
    assert r1.status_code == 200
    assert opened_urls == ["https://web.whatsapp.com"]
    assert client.get("/api/voice/context", headers=headers).json()["active_app"] == "whatsapp"

    # Turn 2: draft message -> creates pending approval and stores active_target + pending_approval_id
    r2 = client.post(
        "/api/agent/run",
        json={"goal": "message to venky type hello where are you?"},
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["state"] == "WAITING_FOR_APPROVAL"
    ctx = client.get("/api/voice/context", headers=headers).json()
    assert ctx["active_target"] == "venky"
    assert ctx["pending_approval_id"].startswith("act-")

    # Turn 3: say "send that message" -> approves and clears pending_approval_id
    r3 = client.post("/api/tasks", json={"prompt": "send that message"}, headers=headers)
    assert r3.status_code == 200
    assert "Approved sending" in r3.json()["summary"]
    assert client.get("/api/voice/context", headers=headers).json()["pending_approval_id"] == ""
    assert client.get("/api/state", headers=headers).json()["pending_approvals"] == []


def test_multiturn_voice_cancel_clears_pending_approval() -> None:
    auth = SessionAuthManager(initial_token="voice-cancel-tok")
    app = create_app(auth_manager=auth)
    client = TestClient(app)
    headers = {"Authorization": "Bearer voice-cancel-tok"}

    r1 = client.post(
        "/api/agent/run",
        json={"goal": "message to alex type see you soon"},
        headers=headers,
    )
    assert r1.status_code == 200
    assert client.get("/api/voice/context", headers=headers).json()["pending_approval_id"] != ""

    r2 = client.post("/api/tasks", json={"prompt": "cancel"}, headers=headers)
    assert r2.status_code == 200
    assert "cancelled" in r2.json()["summary"].lower()
    assert client.get("/api/voice/context", headers=headers).json()["pending_approval_id"] == ""
    assert client.get("/api/state", headers=headers).json()["pending_approvals"] == []
