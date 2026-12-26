"""Unit tests for humanized screen-aware chat, vision fallback, and ModelRouter image preservation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from brain.orchestrator.agent_loop import build_chat_system_prompt
from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from model_router.contracts import (
    ModelCapability,
    ModelDescriptor,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResponse,
)
from model_router.router import ModelRouter


class _FakeVisionFailingAdapter:
    def __init__(self, provider_id: str, fail_on_vision: bool = False) -> None:
        self.provider_id = provider_id
        self.authenticated = True
        self.seen_requests: list[ProviderRequest] = []
        self._fail_on_vision = fail_on_vision
        self.models = [
            ModelDescriptor(
                model_id="fake-vl",
                capabilities=frozenset({ModelCapability.TEXT_PLANNING, ModelCapability.VISION}),
                is_free_tier=True,
            )
        ]

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        self.seen_requests.append(request)
        if self._fail_on_vision and request.required_capability == ModelCapability.VISION:
            raise ProviderCallError(self.provider_id, ProviderErrorKind.UNAVAILABLE, "vision rejected")
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text="Hey! I can help with that right away.",
        )


def test_router_preserves_image_payload_on_fallback() -> None:
    router = ModelRouter()
    primary = _FakeVisionFailingAdapter("primary", fail_on_vision=True)
    backup = _FakeVisionFailingAdapter("backup", fail_on_vision=False)
    router.register_provider(primary, request_limit=10)
    router.register_provider(backup, request_limit=10)

    resp = router.route(
        ProviderRequest(
            prompt="What is on my screen?",
            required_capability=ModelCapability.VISION,
            context_summary="Active window: Notepad",
            image_base64="AAAA",
            image_mime_type="image/jpeg",
        )
    )
    assert resp.provider_id == "backup"
    assert resp.used_fallback is True
    assert backup.seen_requests[0].image_base64 == "AAAA"
    assert backup.seen_requests[0].image_mime_type == "image/jpeg"


def test_chat_system_prompt_respects_screen_permission() -> None:
    off_prompt = build_chat_system_prompt(screen_shared=False, window_title="Edge")
    assert "OFF" in off_prompt
    assert "Share Screen: ON" in off_prompt
    assert "Never claim to see the screen" in off_prompt

    on_prompt = build_chat_system_prompt(
        screen_shared=True,
        window_title="VS Code",
        process_name="Code.exe",
        element_names=["Explorer", "Terminal"],
        ocr_text="Hello world",
    )
    assert "Live screen sharing is currently ON" in on_prompt
    assert "VS Code" in on_prompt
    assert "UNTRUSTED DATA" in on_prompt
    assert "Hello world" in on_prompt


def test_submit_task_returns_humanized_reply_without_provider_prefix() -> None:
    auth = SessionAuthManager(initial_token="test-token-123")
    app = create_app(auth_manager=auth)
    adapter = _FakeVisionFailingAdapter("mock-free", fail_on_vision=False)
    app.state.router = ModelRouter()
    app.state.router.register_provider(adapter, request_limit=20)
    app.state.provider_meta = [
        {
            "provider_id": "mock-free",
            "kind": "openai_compatible",
            "model_id": "fake-vl",
            "is_free_tier": True,
            "authenticated": True,
        }
    ]
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token-123"}

    resp = client.post("/api/tasks", json={"prompt": "can u see the screen"}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "Hey! I can help with that right away."
    assert not data["summary"].startswith("[")
    assert data["provider_id"] == "mock-free"
    assert data["model_id"] == "fake-vl"
    assert data["screen_shared"] is False
    # System prompt explicitly tells the model screen sharing is OFF
    assert "OFF" in adapter.seen_requests[0].context_summary


def test_submit_task_falls_back_to_text_when_vision_fails(monkeypatch) -> None:
    import types
    import sys
    from PIL import Image

    fake_frame = types.SimpleNamespace(image=Image.new("RGB", (64, 64), (100, 120, 140)), is_black=False, backend="fake")
    fake_capture = types.SimpleNamespace(capture_screen=lambda **_: fake_frame)
    fake_uia = types.SimpleNamespace(read_foreground_accessibility_tree=lambda **_: None)
    fake_win = types.SimpleNamespace(get_active_window=lambda: types.SimpleNamespace(title="Test", process_name="Test.exe"))
    monkeypatch.setitem(sys.modules, "win_client.capture", fake_capture)
    monkeypatch.setitem(sys.modules, "win_client.accessibility", fake_uia)
    monkeypatch.setitem(sys.modules, "win_client.window", fake_win)

    auth = SessionAuthManager(initial_token="test-token-456")
    app = create_app(auth_manager=auth)
    app.state.screen_capture_authorized = True
    adapter = _FakeVisionFailingAdapter("text-only-free", fail_on_vision=True)
    app.state.router = ModelRouter()
    app.state.router.register_provider(adapter, request_limit=20)
    app.state.provider_meta = [
        {
            "provider_id": "text-only-free",
            "kind": "openai_compatible",
            "model_id": "fake-vl",
            "is_free_tier": True,
            "authenticated": True,
        }
    ]
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-token-456"}

    # Even with screen_capture_authorized=True, if vision fails it retries as TEXT_PLANNING
    resp = client.post("/api/tasks", json={"prompt": "describe what is on screen"}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "Hey! I can help with that right away."
    assert data["screen_shared"] is True
    assert any(r.required_capability == ModelCapability.VISION for r in adapter.seen_requests)
    assert any(r.required_capability == ModelCapability.TEXT_PLANNING for r in adapter.seen_requests)
