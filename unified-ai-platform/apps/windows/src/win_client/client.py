"""Windows 11 loopback WebSocket client integrating native modules with Brain."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import websockets

from .emergency_stop import EmergencyStopController
from .input import SafeInputController
from .window import get_active_window

PROTOCOL_VERSION = "1.0.0"

WINDOWS_SUPPORTED_ACTIONS = [
    "INSPECT_SCREEN",
    "GET_ACTIVE_WINDOW",
    "READ_ACCESSIBILITY_TREE",
    "CLICK_ELEMENT",
    "CLICK_COORDINATE",
    "TYPE_TEXT",
    "SCROLL",
    "PRESS_KEY",
    "CAPTURE_SCREEN_REGION",
    "WAIT_FOR_STATE",
]


def build_auth_hello(token: str, device_id: str) -> dict[str, Any]:
    return {
        "message_id": str(uuid.uuid4()),
        "protocol_version": PROTOCOL_VERSION,
        "message_type": "AUTH_HELLO",
        "session_id": "unauthenticated",
        "device_id": device_id,
        "correlation_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": {
            "token": token,
            "platform": "WINDOWS_11",
            "supported_actions": WINDOWS_SUPPORTED_ACTIONS,
        },
    }


async def connect_and_handshake(ws_url: str, token: str, device_id: str = "win11-local") -> dict[str, Any]:
    """Authenticate with loopback Brain server and return AUTH_ACK envelope."""
    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps(build_auth_hello(token, device_id)))
        raw = await ws.recv()
        return json.loads(raw)


def get_local_window_snapshot() -> dict[str, Any] | None:
    """Return active window metadata as a JSON-serializable dict."""
    info = get_active_window()
    if info is None:
        return None
    return {
        "hwnd": info.hwnd,
        "title": info.title,
        "pid": info.pid,
        "process_name": info.process_name,
        "bounds": list(info.bounds),
        "is_minimized": info.is_minimized,
    }


__all__ = [
    "EmergencyStopController",
    "SafeInputController",
    "build_auth_hello",
    "connect_and_handshake",
    "get_local_window_snapshot",
]
