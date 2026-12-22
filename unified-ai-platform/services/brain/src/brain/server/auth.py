"""Ephemeral session token authentication for local loopback control (ARCH_010, SEC_013)."""

import hmac
import os
import secrets


class SessionAuthManager:
    """Issues and verifies ephemeral CSPRNG bearer tokens in constant time."""

    def __init__(self, initial_token: str | None = None) -> None:
        self._token = initial_token or os.environ.get("ASTA_SESSION_TOKEN") or secrets.token_urlsafe(32)

    @property
    def token(self) -> str:
        return self._token

    def verify(self, candidate: str | None) -> bool:
        if not candidate or not isinstance(candidate, str) or not candidate.isascii():
            return False
        return hmac.compare_digest(self._token, candidate)
