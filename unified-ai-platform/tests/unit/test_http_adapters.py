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


def test_multimodal_image_payload_serialization() -> None:
    import json

    captured_oa: dict = {}

    def oa_handler(request: httpx.Request) -> httpx.Response:
        captured_oa.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"choices": [{"message": {"content": "I see a button"}}]})

    oa = OpenAICompatibleAdapter(
        provider_id="oa-vis",
        base_url="https://example.com/v1",
        model_id="vision-model",
        api_key="dummy",
        client=httpx.Client(transport=httpx.MockTransport(oa_handler)),
    )
    oa.generate(
        ProviderRequest(
            prompt="What is on screen?",
            required_capability=ModelCapability.VISION,
            image_base64="AAAA",
        ),
        oa.models[0],
    )
    assert captured_oa["messages"][0]["content"][1]["type"] == "image_url"
    assert "data:image/jpeg;base64,AAAA" in captured_oa["messages"][0]["content"][1]["image_url"]["url"]

    captured_gem: dict = {}

    def gem_handler(request: httpx.Request) -> httpx.Response:
        captured_gem.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    gem = GeminiAdapter(
        api_key="dummy",
        client=httpx.Client(transport=httpx.MockTransport(gem_handler)),
    )
    gem.generate(
        ProviderRequest(
            prompt="Describe",
            required_capability=ModelCapability.VISION,
            image_base64="BBBB",
        ),
        gem.models[0],
    )
    assert captured_gem["contents"][0]["parts"][1]["inline_data"]["data"] == "BBBB"
