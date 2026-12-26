"""Common AI provider adapter contracts and quota/error models (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class ModelCapability(str, Enum):
    TEXT_PLANNING = "text_planning"
    VISION = "vision"
    TOOL_CALLING = "tool_calling"


class ProviderErrorKind(str, Enum):
    QUOTA_EXCEEDED = "quota_exceeded"
    RATE_LIMITED = "rate_limited"
    AUTH_FAILED = "auth_failed"
    NETWORK_ERROR = "network_error"
    UNAVAILABLE = "unavailable"


class ProviderCallError(Exception):
    def __init__(self, provider_id: str, kind: ProviderErrorKind, message: str) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.kind = kind
        self.message = message


class NoAvailableProviderError(Exception):
    """Raised when all configured providers fail or lack required capabilities."""


@dataclass(frozen=True)
class ModelDescriptor:
    model_id: str
    capabilities: frozenset[ModelCapability]
    is_free_tier: bool = True


@dataclass(frozen=True)
class ProviderRequest:
    prompt: str
    required_capability: ModelCapability = ModelCapability.TEXT_PLANNING
    context_summary: str = ""
    image_base64: str = ""
    image_mime_type: str = "image/jpeg"
    history: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class ProviderResponse:
    provider_id: str
    model_id: str
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    used_fallback: bool = False
    summarized_context: str = ""


@dataclass
class QuotaState:
    requests_used: int = 0
    request_limit: int = 100
    exhausted: bool = False
    tokens_used: int = 0
    last_latency_ms: int = 0
    cooldown_until: float = 0.0
    auth_failed: bool = False
    last_error: str = ""


class ProviderAdapter(Protocol):
    provider_id: str
    authenticated: bool
    models: list[ModelDescriptor]

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse: ...
