"""Unit tests for multi-provider failover, cooldowns, auth_failed skip, and rolling history preservation."""

from __future__ import annotations

from model_router.contracts import (
    ModelCapability,
    ModelDescriptor,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResponse,
)
from model_router.router import ModelRouter


class _StubProvider:
    def __init__(self, provider_id: str, fail_kind: ProviderErrorKind | None = None) -> None:
        self.provider_id = provider_id
        self.authenticated = True
        self.fail_kind = fail_kind
        self.calls = 0
        self.seen_history: tuple[dict[str, str], ...] = ()
        self.models = [
            ModelDescriptor(
                model_id=f"{provider_id}-model",
                capabilities=frozenset({ModelCapability.TEXT_PLANNING}),
                is_free_tier=True,
            )
        ]

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        self.calls += 1
        self.seen_history = request.history
        if self.fail_kind is not None:
            raise ProviderCallError(self.provider_id, self.fail_kind, "simulated error")
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text="Recovered seamlessly!",
            prompt_tokens=15,
            completion_tokens=10,
        )


def test_router_preserves_rolling_history_and_tracks_tokens_and_latency() -> None:
    router = ModelRouter()
    p1 = _StubProvider("groq-fast", fail_kind=ProviderErrorKind.RATE_LIMITED)
    p2 = _StubProvider("openrouter-free", fail_kind=None)
    router.register_provider(p1, request_limit=10)
    router.register_provider(p2, request_limit=10)

    history = (
        {"role": "user", "content": "Open Instagram"},
        {"role": "assistant", "content": "Opened Instagram."},
    )
    resp = router.route(ProviderRequest(prompt="What did I just ask?", history=history))
    assert resp.provider_id == "openrouter-free"
    assert resp.used_fallback is True
    assert p2.seen_history == history

    q1 = router.get_quota_state("groq-fast")
    assert q1 is not None and q1.cooldown_until > 0

    q2 = router.get_quota_state("openrouter-free")
    assert q2 is not None and q2.tokens_used == 25
    assert q2.last_latency_ms >= 1

    # Next call skips groq-fast immediately during cooldown (calls stays 1!)
    router.route(ProviderRequest(prompt="Next turn", history=history))
    assert p1.calls == 1
    assert p2.calls == 2


def test_router_skips_auth_failed_provider_permanently() -> None:
    router = ModelRouter()
    bad = _StubProvider("gemini-free", fail_kind=ProviderErrorKind.AUTH_FAILED)
    good = _StubProvider("groq-fast", fail_kind=None)
    router.register_provider(bad, request_limit=10)
    router.register_provider(good, request_limit=10)

    router.route(ProviderRequest(prompt="Hello"))
    q_bad = router.get_quota_state("gemini-free")
    assert q_bad is not None and q_bad.auth_failed is True
    assert bad.calls == 1

    router.route(ProviderRequest(prompt="Second message"))
    assert bad.calls == 1
    assert good.calls == 2
