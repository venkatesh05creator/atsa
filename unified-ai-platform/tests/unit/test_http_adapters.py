"""Unit tests for OpenAICompatibleAdapter and GeminiAdapter using httpx.MockTransport."""

import httpx
import pytest

from model_router.contracts import (
    ModelCapability,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
)
from model_router.http_adapters import GeminiAdapter, OpenAICompatibleAdapter
from model_router.router import ModelRouter


def test_openai_compatible_adapter_success_and_rate_limit() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Click Save button"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            },
        )

    client_ok = httpx.Client(transport=httpx.MockTransport(ok_handler))
    adapter = OpenAICompatibleAdapter(
        provider_id="mock-oa",
        base_url="http://127.0.0.1:11434/v1",
        model_id="llama3",
        client=client_ok,
    )
    router = ModelRouter()
    router.register_provider(adapter)
    resp = router.route(ProviderRequest(prompt="Save file", required_capability=ModelCapability.TEXT_PLANNING))
    assert resp.text == "Click Save button"
    assert resp.prompt_tokens == 12

    def rl_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="quota exceeded")

    rl_adapter = OpenAICompatibleAdapter(
        provider_id="mock-rl",
        base_url="http://127.0.0.1:11434/v1",
        model_id="llama3",
        client=httpx.Client(transport=httpx.MockTransport(rl_handler)),
    )
    with pytest.raises(ProviderCallError) as exc:
        rl_adapter.generate(ProviderRequest(prompt="hi"), rl_adapter.models[0])
    assert exc.value.kind == ProviderErrorKind.RATE_LIMITED


def test_gemini_adapter_success() -> None:
    def gemini_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Hello from Gemini"}]}}],
                "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3},
            },
        )

    adapter = GeminiAdapter(
        api_key="dummy-test-key",
        client=httpx.Client(transport=httpx.MockTransport(gemini_handler)),
    )
    resp = adapter.generate(ProviderRequest(prompt="Say hello"), adapter.models[0])
    assert resp.text == "Hello from Gemini"
    assert resp.completion_tokens == 3
