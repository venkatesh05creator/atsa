"""HTTP AI provider adapters using httpx (zero extra deps, memory-only credentials)."""

from __future__ import annotations

from typing import Any

import httpx

from .contracts import (
    ModelCapability,
    ModelDescriptor,
    ProviderCallError,
    ProviderErrorKind,
    ProviderRequest,
    ProviderResponse,
)


def _map_status_error(provider_id: str, status_code: int, body: str) -> ProviderCallError:
    if status_code in (401, 403):
        return ProviderCallError(provider_id, ProviderErrorKind.AUTH_FAILED, f"HTTP {status_code}")
    if status_code == 429:
        return ProviderCallError(provider_id, ProviderErrorKind.RATE_LIMITED, "HTTP 429 rate limited")
    return ProviderCallError(provider_id, ProviderErrorKind.UNAVAILABLE, f"HTTP {status_code}: {body[:160]}")


class OpenAICompatibleAdapter:
    """Adapter for OpenAI-compatible chat completion APIs (OpenRouter, Groq, Ollama, etc.)."""

    def __init__(
        self,
        *,
        provider_id: str,
        base_url: str,
        model_id: str,
        api_key: str = "",
        is_free_tier: bool = True,
        supports_vision: bool = True,
        timeout_seconds: float = 8.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.base_url = base_url.rstrip("/")
        self.model_id = model_id
        self._api_key = api_key
        self.authenticated = bool(api_key) or self.base_url.startswith(("http://127.0.0.1", "http://localhost"))
        caps = {ModelCapability.TEXT_PLANNING, ModelCapability.TOOL_CALLING}
        if supports_vision:
            caps.add(ModelCapability.VISION)
        self.models = [
            ModelDescriptor(
                model_id=model_id,
                capabilities=frozenset(caps),
                is_free_tier=is_free_tier,
            )
        ]
        self._timeout = timeout_seconds
        self._client = client

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        messages: list[dict[str, Any]] = []
        if request.context_summary:
            messages.append({"role": "system", "content": f"Context: {request.context_summary}"})
        for turn in request.history[-10:]:
            role = turn.get("role", "")
            content = turn.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        if request.image_base64:
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": request.prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{request.image_mime_type};base64,{request.image_base64}"},
                    },
                ],
            })
        else:
            messages.append({"role": "user", "content": request.prompt})

        payload = {"model": model.model_id, "messages": messages}
        url = f"{self.base_url}/chat/completions"

        try:
            if self._client is not None:
                resp = self._client.post(url, json=payload, headers=headers, timeout=self._timeout)
            else:
                with httpx.Client(timeout=self._timeout) as c:
                    resp = c.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderCallError(self.provider_id, ProviderErrorKind.NETWORK_ERROR, str(exc)) from exc

        if resp.status_code >= 400:
            raise _map_status_error(self.provider_id, resp.status_code, resp.text)

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ProviderCallError(self.provider_id, ProviderErrorKind.UNAVAILABLE, "Empty choices in response")
        text = str(choices[0].get("message", {}).get("content", "")).strip()
        usage = data.get("usage") or {}
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text=text,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
        )


class GeminiAdapter:
    """Adapter for Google Gemini REST API (generateContent)."""

    def __init__(
        self,
        *,
        provider_id: str = "gemini",
        model_id: str = "gemini-2.0-flash",
        api_key: str,
        is_free_tier: bool = True,
        timeout_seconds: float = 8.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.model_id = model_id
        self._api_key = api_key
        self.authenticated = bool(api_key)
        self.models = [
            ModelDescriptor(
                model_id=model_id,
                capabilities=frozenset({ModelCapability.TEXT_PLANNING, ModelCapability.VISION}),
                is_free_tier=is_free_tier,
            )
        ]
        self._timeout = timeout_seconds
        self._client = client

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model.model_id}:generateContent?key={self._api_key}"
        )
        history_lines = "\n".join(
            f"{t.get('role', 'user').upper()}: {t.get('content', '')}"
            for t in request.history[-10:]
            if t.get("content")
        )
        prefix = "\n\n".join(p for p in (request.context_summary, history_lines) if p)
        prompt_text = f"{prefix}\n\n{request.prompt}".strip() if prefix else request.prompt
        parts: list[dict] = [{"text": prompt_text}]
        if request.image_base64:
            parts.append({
                "inline_data": {
                    "mime_type": request.image_mime_type,
                    "data": request.image_base64,
                }
            })
        payload = {"contents": [{"parts": parts}]}

        try:
            if self._client is not None:
                resp = self._client.post(url, json=payload, timeout=self._timeout)
            else:
                with httpx.Client(timeout=self._timeout) as c:
                    resp = c.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise ProviderCallError(self.provider_id, ProviderErrorKind.NETWORK_ERROR, str(exc)) from exc

        if resp.status_code >= 400:
            raise _map_status_error(self.provider_id, resp.status_code, resp.text)

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderCallError(self.provider_id, ProviderErrorKind.UNAVAILABLE, "Empty candidates in response")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts).strip()
        usage = data.get("usageMetadata") or {}
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text=text,
            prompt_tokens=int(usage.get("promptTokenCount", 0)),
            completion_tokens=int(usage.get("candidatesTokenCount", 0)),
        )
