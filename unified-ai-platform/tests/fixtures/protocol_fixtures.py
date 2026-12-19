"""Shared test fixtures for Phase 1 protocol, policy, and security tests."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from brain.protocol.digest import compute_action_digest
from brain.protocol.models import (
    ActionType,
    ExecutionMode,
    PairingState,
    PlatformType,
    SessionInfo,
    SUPPORTED_PROTOCOL_VERSION,
)


def make_session(
    *,
    authenticated: bool = True,
    supported_actions: list[ActionType] | None = None,
) -> SessionInfo:
    return SessionInfo(
        session_id="sess-001",
        device_id="dev-fake-01",
        platform=PlatformType.TEST_FAKE,
        pairing_state=PairingState.PAIRED,
        execution_mode=ExecutionMode.DRY_RUN,
        supported_actions=(
            supported_actions
            if supported_actions is not None
            else [
                ActionType.INSPECT_SCREEN,
                ActionType.GET_ACTIVE_WINDOW,
                ActionType.CLICK_ELEMENT,
                ActionType.TYPE_TEXT,
            ]
        ),
        authenticated=authenticated,
    )


def make_raw_action(
    *,
    action_type: str = "INSPECT_SCREEN",
    risk_category: str = "READ_ONLY",
    screen_capture_authorized: bool = True,
    input_authorized: bool = True,
    expired: bool = False,
    mandatory_approval_reason: str | None = None,
    protocol_version: str = SUPPORTED_PROTOCOL_VERSION,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    expiry = (now - timedelta(minutes=5)) if expired else (now + timedelta(minutes=5))
    data: dict[str, Any] = {
        "action_id": f"act-{uuid.uuid4().hex[:8]}",
        "session_id": "sess-001",
        "device_id": "dev-fake-01",
        "protocol_version": protocol_version,
        "action_type": action_type,
        "target_application": "Notepad",
        "target_window": "Untitled - Notepad",
        "target_element": "Editor",
        "parameters": {"region": "full"},
        "permission_context": {
            "granted_scopes": ["screen.read", "input.write"],
            "screen_capture_authorized": screen_capture_authorized,
            "input_authorized": input_authorized,
        },
        "risk_category": risk_category,
        "approval_status": "PENDING",
        "expiry": expiry.isoformat(),
        "correlation_id": f"corr-{uuid.uuid4().hex[:8]}",
        "execution_mode": "dry_run",
        "mandatory_approval_reason": mandatory_approval_reason,
    }
    data["action_digest"] = compute_action_digest(data)
    return data


def make_raw_envelope(
    message_type: str,
    payload: dict[str, Any],
    *,
    session_id: str = "sess-001",
    protocol_version: str = SUPPORTED_PROTOCOL_VERSION,
) -> dict[str, Any]:
    return {
        "message_id": str(uuid.uuid4()),
        "protocol_version": protocol_version,
        "message_type": message_type,
        "session_id": session_id,
        "device_id": "dev-fake-01",
        "correlation_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
