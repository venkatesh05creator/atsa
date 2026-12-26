"""Unit tests for Semantic Screen Map, CLICK_ITEM parsing, and supports_vision capability gating."""

from __future__ import annotations

import types

from brain.orchestrator.agent_loop import parse_model_step
from brain.perception.screen_map import (
    build_screen_map,
    format_screen_map_for_prompt,
    resolve_screen_map_item,
)
from model_router.contracts import ModelCapability
from model_router.http_adapters import OpenAICompatibleAdapter


def test_openai_adapter_respects_supports_vision_flag() -> None:
    text_only = OpenAICompatibleAdapter(
        provider_id="groq-fast",
        base_url="https://api.groq.com/openai/v1",
        model_id="llama-3.3-70b-versatile",
        api_key="dummy",
        supports_vision=False,
    )
    assert ModelCapability.VISION not in text_only.models[0].capabilities
    assert ModelCapability.TEXT_PLANNING in text_only.models[0].capabilities

    vl = OpenAICompatibleAdapter(
        provider_id="openrouter-free",
        base_url="https://openrouter.ai/api/v1",
        model_id="nvidia/nemotron-3.5-super-vl:free",
        api_key="dummy",
        supports_vision=True,
    )
    assert ModelCapability.VISION in vl.models[0].capabilities


def test_screen_map_merges_uia_and_ocr_and_redacts_passwords() -> None:
    uia_els = [
        types.SimpleNamespace(name="Password", bounds=(10, 10, 100, 40), is_password=True),
        types.SimpleNamespace(name="Messages", bounds=(20, 300, 140, 340), is_password=False),
    ]
    ocr_regs = [
        types.SimpleNamespace(text="Messages", bounds=(22, 302, 138, 338)),  # duplicate of UIA
        types.SimpleNamespace(text="Stories", bounds=(200, 120, 320, 160)),
    ]
    items = build_screen_map(uia_elements=uia_els, ocr_regions=ocr_regs)
    assert len(items) == 2
    assert items[0].label == "Messages"
    assert items[0].center_x == 80
    assert items[0].center_y == 320
    assert items[1].label == "Stories"
    assert "Password" not in format_screen_map_for_prompt(items)

    resolved = resolve_screen_map_item(items, 2)
    assert resolved is not None and resolved.label == "Stories"
    assert resolve_screen_map_item(items, 99) is None


def test_parse_click_item_canonical_and_shorthand() -> None:
    s1 = parse_model_step('{"action_type": "CLICK_ITEM", "parameters": {"item_id": 3}}')
    assert s1.action_type == "CLICK_ITEM"
    assert s1.parameters == {"item_id": 3}

    s2 = parse_model_step('{"action": "click", "item_id": 5}')
    assert s2.action_type == "CLICK_ITEM"
    assert s2.parameters == {"item_id": 5}
