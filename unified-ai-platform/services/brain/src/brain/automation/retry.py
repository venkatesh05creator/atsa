"""Bounded retry controller for safe automation."""

from __future__ import annotations

from ..protocol.errors import ErrorCode, ProtocolError

NON_RETRYABLE_ERRORS = frozenset({
    ErrorCode.POLICY_DENIED,
    ErrorCode.APPROVAL_REQUIRED,
    ErrorCode.APPROVAL_EXPIRED,
    ErrorCode.APPROVAL_MISMATCH,
    ErrorCode.AUTH_REQUIRED,
    ErrorCode.AUTH_FAILED,
    ErrorCode.UNSUPPORTED_ACTION,
    ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
    ErrorCode.UNKNOWN_SECURITY_FIELD,
    ErrorCode.INTERRUPTED,
})


class RetryController:
    """Allows bounded retries only for explicitly retryable, non-security errors."""

    def __init__(self, max_attempts: int = 2) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.max_attempts = max_attempts

    def can_retry(self, attempt: int, error: Exception) -> bool:
        if attempt >= self.max_attempts:
            return False
        if isinstance(error, InterruptedError):
            return False
        if isinstance(error, ProtocolError):
            if error.error_code in NON_RETRYABLE_ERRORS:
                return False
            return error.retryable
        return False
