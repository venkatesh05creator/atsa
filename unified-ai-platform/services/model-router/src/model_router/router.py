"""Quota-aware ModelRouter with context-preserving fallback (MODULE_02)."""

from __future__ import annotations

import time

from .contracts import (
    ModelCapability,
    ModelDescriptor,
    NoAvailableProviderError,
    ProviderAdapter,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResponse,
    QuotaState,
)


def summarize_context(text: str, max_chars: int = 240) -> str:
    """Compact context deterministically during provider fallback transitions."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3] + "..."


class ModelRouter:
    """Routes requests across configured adapters, tracking quotas and falling back safely."""

    def __init__(self) -> None:
        self._adapters: list[ProviderAdapter] = []
        self._quotas: dict[str, QuotaState] = {}

    def register_provider(self, adapter: ProviderAdapter, *, request_limit: int = 100) -> None:
        self._adapters = [a for a in self._adapters if a.provider_id != adapter.provider_id]
        self._adapters.append(adapter)
        self._quotas[adapter.provider_id] = QuotaState(request_limit=request_limit)

    def get_quota_state(self, provider_id: str) -> QuotaState | None:
        return self._quotas.get(provider_id)

    def _select_model(
        self,
        adapter: ProviderAdapter,
        capability: ModelCapability,
        *,
        free_only: bool = False,
    ) -> ModelDescriptor | None:
        candidates = [
            m
            for m in adapter.models
            if capability in m.capabilities and (not free_only or m.is_free_tier)
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda m: (not m.is_free_tier, m.model_id))
        return candidates[0]

    def route(self, request: ProviderRequest) -> ProviderResponse:
        errors: list[str] = []
        used_fallback = False
        active_request = request

        # Pass 1: try free-tier models across all providers; Pass 2: paid fallback
        attempts: list[tuple[ProviderAdapter, ModelDescriptor]] = []
        for free_only in (True, False):
            for adapter in self._adapters:
                model = self._select_model(adapter, request.required_capability, free_only=free_only)
                if model is not None and (adapter, model) not in attempts:
                    attempts.append((adapter, model))

        if not attempts:
            raise NoAvailableProviderError(
                f"No configured AI provider supports {request.required_capability.value}"
            )

        for idx, (adapter, model) in enumerate(attempts):
            quota = self._quotas[adapter.provider_id]
            now = time.monotonic()
            if not adapter.authenticated:
                errors.append(f"{adapter.provider_id}: unauthenticated")
                continue
            if quota.auth_failed:
                errors.append(f"{adapter.provider_id}: auth_failed (skipped)")
                used_fallback = True
                continue
            if quota.cooldown_until > now:
                remaining = int(quota.cooldown_until - now) + 1
                errors.append(f"{adapter.provider_id}: cooldown ({remaining}s remaining)")
                used_fallback = True
                continue
            if quota.exhausted or quota.requests_used >= quota.request_limit:
                quota.exhausted = True
                errors.append(f"{adapter.provider_id}: quota exhausted")
                used_fallback = True
                continue

            if idx > 0 or used_fallback:
                summary = summarize_context(request.context_summary or request.prompt)
                active_request = ProviderRequest(
                    prompt=request.prompt,
                    required_capability=request.required_capability,
                    context_summary=summary,
                    image_base64=request.image_base64,
                    image_mime_type=request.image_mime_type,
                    history=request.history,
                )
                used_fallback = True

            t0 = time.monotonic()
            try:
                resp = adapter.generate(active_request, model)
                quota.last_latency_ms = max(1, int((time.monotonic() - t0) * 1000))
                quota.requests_used += 1
                quota.tokens_used += resp.prompt_tokens + resp.completion_tokens
                quota.last_error = ""
                return ProviderResponse(
                    provider_id=resp.provider_id,
                    model_id=resp.model_id,
                    text=resp.text,
                    prompt_tokens=resp.prompt_tokens,
                    completion_tokens=resp.completion_tokens,
                    used_fallback=used_fallback,
                    summarized_context=active_request.context_summary,
                )
            except ProviderCallError as exc:
                quota.last_latency_ms = max(1, int((time.monotonic() - t0) * 1000))
                quota.last_error = f"{exc.kind.value}: {exc.message[:120]}"
                if exc.kind == ProviderErrorKind.AUTH_FAILED:
                    quota.auth_failed = True
                elif exc.kind == ProviderErrorKind.RATE_LIMITED:
                    quota.cooldown_until = time.monotonic() + 60.0
                elif exc.kind == ProviderErrorKind.QUOTA_EXCEEDED:
                    quota.exhausted = True
                errors.append(f"{adapter.provider_id}: {exc.kind.value} ({exc.message})")
                used_fallback = True
                continue

        raise NoAvailableProviderError(
            "No configured AI provider succeeded: " + ("; ".join(errors) if errors else "no providers registered")
        )
