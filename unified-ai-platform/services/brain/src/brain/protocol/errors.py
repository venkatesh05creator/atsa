"""Typed protocol and policy error definitions."""

from enum import Enum
from typing import Any, Optional


class ErrorCode(str, Enum):
    INVALID_ENVELOPE = "INVALID_ENVELOPE"
    UNSUPPORTED_PROTOCOL_VERSION = "UNSUPPORTED_PROTOCOL_VERSION"
    UNKNOWN_SECURITY_FIELD = "UNKNOWN_SECURITY_FIELD"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    AUTH_FAILED = "AUTH_FAILED"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    POLICY_DENIED = "POLICY_DENIED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    UNSUPPORTED_ACTION = "UNSUPPORTED_ACTION"
    INTERRUPTED = "INTERRUPTED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ProtocolError(Exception):
    """Structured error raised on protocol, state, or policy violations."""

    def __init__(
        self,
        error_code: ErrorCode,
        message: str,
        *,
        retryable: bool = False,
        correlation_id: str = "unknown",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.retryable = retryable
        self.correlation_id = correlation_id
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error_code": self.error_code.value,
            "message": self.message,
            "retryable": self.retryable,
            "correlation_id": self.correlation_id,
        }
        if self.details:
            payload["details"] = self.details
        return payload
