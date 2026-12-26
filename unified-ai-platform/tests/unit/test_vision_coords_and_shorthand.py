"""Unit tests for vision shorthand action parsing and screenshot->screen coordinate scaling."""

from __future__ import annotations

from brain.orchestrator.agent_loop import parse_model_step, scale_image_point


def test_parse_vision_shorthand_click_coordinates() -> None:
    raw = (
        "I'll click on the first story circle in the Stories row.\n\n"
        '```json\n{\n  "coordinates": [[195, 265]],\n  "action": "click"\n}\n```'
    )
    step = parse_model_step(raw)
    assert step.action_type == "CLICK_COORDINATE"
    assert step.parameters == {"x": 195, "y": 265}


def test_parse_vision_shorthand_type_scroll_press_and_reject_unsafe() -> None:
    t = parse_model_step('{"action": "type", "text": "hello", "point": [100, 200]}')
    assert t.action_type == "TYPE_TEXT"
    assert t.parameters == {"text": "hello", "x": 100, "y": 200}

    s = parse_model_step('{"action": "scroll", "direction": "down"}')
    assert s.action_type == "SCROLL"
    assert s.parameters == {"delta_y": -3}

    p = parse_model_step('{"action": "press", "key": "enter"}')
    assert p.action_type == "PRESS_KEY"
    assert p.parameters == {"key": "enter"}

    bad = parse_model_step('{"action": "shell", "cmd": "whoami"}')
    assert bad.action_type == "DONE"
    assert "Rejected unsupported" in bad.parameters["message"]


def test_scale_image_point_maps_and_clamps() -> None:
    assert scale_image_point(
        320, 180, image_width=640, image_height=360, screen_width=1920, screen_height=1080
    ) == (960, 540)
    assert scale_image_point(
        999, -10, image_width=640, image_height=360, screen_width=1920, screen_height=1080
    ) == (1919, 0)
