"""Canonical SHA-256 digest calculation for approval binding (SEC_020)."""

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _norm(val: Any) -> Any:
    return val.value if isinstance(val, Enum) else val


def _norm_expiry(val: Any) -> str:
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    s = str(val)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def compute_action_digest(action_data: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest over action target & parameters.

    Excludes mutable approval_status and action_digest itself so the digest
    uniquely identifies the exact proposed action, target, context, and expiry.
    """
    canonical_fields = {
        "action_id": action_data["action_id"],
        "session_id": action_data["session_id"],
        "device_id": action_data["device_id"],
        "protocol_version": action_data["protocol_version"],
        "action_type": str(_norm(action_data["action_type"])),
        "target_application": action_data.get("target_application"),
        "target_window": action_data.get("target_window"),
        "target_element": action_data.get("target_element"),
        "parameters": action_data.get("parameters", {}),
        "risk_category": str(_norm(action_data["risk_category"])),
        "expiry": _norm_expiry(action_data["expiry"]),
        "execution_mode": str(_norm(action_data.get("execution_mode", "dry_run"))),
        "mandatory_approval_reason": _norm(action_data.get("mandatory_approval_reason")),
    }
    serialized = json.dumps(
        canonical_fields,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
