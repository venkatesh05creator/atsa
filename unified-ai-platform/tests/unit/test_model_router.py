"""Unit tests for quota-aware ModelRouter and context-preserving fallback."""

import pytest

from model_router.contracts import (
    ModelCapability,
    ModelDescriptor,
    NoAvailableProviderError,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResponse,
)
from model_router.router import ModelRouter


class _FakeProvider:
    def __init__(
        self,
        provider_id: str,
        *,
        authenticated: bool = True,
        fail_kind: ProviderErrorKind | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.authenticated = authenticated
        self.fail_kind = fail_kind
        self.models = [
            ModelDescriptor(
                model_id=f"{provider_id}-free",
                capabilities=frozenset({ModelCapability.TEXT_PLANNING}),
                is_free_tier=True,
            )
        ]

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        if self.fail_kind is not None:
            raise ProviderCallError(self.provider_id, self.fail_kind, "Simulated provider error")
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text=f"ok:{request.prompt}",
            prompt_tokens=10,
            completion_tokens=5,
        )


def test_router_falls_back_on_quota_error_and_preserves_context_summary() -> None:
    router = ModelRouter()
    router.register_provider(_FakeProvider("prov-a", fail_kind=ProviderErrorKind.QUOTA_EXCEEDED))
    router.register_provider(_FakeProvider("prov-b"))

    resp = router.route(
        ProviderRequest(
            prompt="Open Notepad and inspect title",
            context_summary="User wants to verify Notepad window state safely.",
        )
    )
    assert resp.provider_id == "prov-b"
    assert resp.used_fallback is True
    assert "Notepad" in resp.summarized_context
    assert router.get_quota_state("prov-a").exhausted is True
    assert router.get_quota_state("prov-b").requests_used == 1


def test_router_raises_explicit_error_when_all_providers_fail() -> None:
    router = ModelRouter()
    router.register_provider(_FakeProvider("prov-a", authenticated=False))
    router.register_provider(_FakeProvider("prov-b", fail_kind=ProviderErrorKind.RATE_LIMITED))

    with pytest.raises(NoAvailableProviderError):
        router.route(ProviderRequest(prompt="hello"))
