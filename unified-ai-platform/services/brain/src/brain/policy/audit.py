"""Redacting audit logger (SEC_016, SEC_018)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

SENSITIVE_KEYS = frozenset({
    "token",
    "auth_token",
    "access_token",
    "refresh_token",
    "password",
    "secret",
    "api_key",
    "otp",
    "authorization",
    "cookie",
    "credential",
    "private_key",
})


def redact_dict(data: Any) -> Any:
    """Recursively redact sensitive keys in dicts and lists."""
    if isinstance(data, dict):
        redacted: dict[str, Any] = {}
        for k, v in data.items():
            if str(k).lower() in SENSITIVE_KEYS:
                redacted[k] = "[REDACTED]"
            else:
                redacted[k] = redact_dict(v)
        return redacted
    if isinstance(data, list):
        return [redact_dict(item) for item in data]
    return data


class AuditLogger:
    """In-memory append-only audit log with automatic secret redaction."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []

    def record(self, event_type: str, details: dict[str, Any]) -> dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "details": redact_dict(details),
        }
        self._events.append(entry)
        return entry

    @property
    def events(self) -> list[dict[str, Any]]:
        return list(self._events)
