"""Quota-aware ModelRouter with context-preserving fallback (MODULE_02)."""

from __future__ import annotations

from typing import Optional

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
        self._adapters.append(adapter)
        self._quotas[adapter.provider_id] = QuotaState(request_limit=request_limit)

    def get_quota_state(self, provider_id: str) -> Optional[QuotaState]:
        return self._quotas.get(provider_id)

    def _select_model(
        self,
        adapter: ProviderAdapter,
        capability: ModelCapability,
    ) -> Optional[ModelDescriptor]:
        # Prefer free-tier models matching required capability
        candidates = [m for m in adapter.models if capability in m.capabilities]
        if not candidates:
            return None
        candidates.sort(key=lambda m: (not m.is_free_tier, m.model_id))
        return candidates[0]

    def route(self, request: ProviderRequest) -> ProviderResponse:
        errors: list[str] = []
        used_fallback = False
        active_request = request

        # Prefer adapters offering free-tier models for the requested capability first
        ordered_adapters = sorted(
            self._adapters,
            key=lambda a: not any(
                m.is_free_tier and request.required_capability in m.capabilities
                for m in a.models
            ),
        )

        for idx, adapter in enumerate(ordered_adapters):
            quota = self._quotas[adapter.provider_id]
            if not adapter.authenticated:
                errors.append(f"{adapter.provider_id}: unauthenticated")
                continue
            if quota.exhausted or quota.requests_used >= quota.request_limit:
                quota.exhausted = True
                errors.append(f"{adapter.provider_id}: quota exhausted")
                used_fallback = True
                continue

            model = self._select_model(adapter, request.required_capability)
            if model is None:
                errors.append(f"{adapter.provider_id}: no model for {request.required_capability.value}")
                continue

            if idx > 0 or used_fallback:
                summary = summarize_context(request.context_summary or request.prompt)
                active_request = ProviderRequest(
                    prompt=request.prompt,
                    required_capability=request.required_capability,
                    context_summary=summary,
                )
                used_fallback = True

            try:
                resp = adapter.generate(active_request, model)
                quota.requests_used += 1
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
                if exc.kind in (ProviderErrorKind.QUOTA_EXCEEDED, ProviderErrorKind.RATE_LIMITED):
                    quota.exhausted = True
                errors.append(f"{adapter.provider_id}: {exc.kind.value} ({exc.message})")
                used_fallback = True
                continue

        raise NoAvailableProviderError(
            "No configured AI provider succeeded: " + ("; ".join(errors) if errors else "no providers registered")
        )
