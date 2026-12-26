"""Unit tests for Skydive-style bounded agent loop and black-frame detection."""

from PIL import Image

from brain.orchestrator.agent_loop import (
    AgentStepRecord,
    build_agent_system_prompt,
    parse_model_step,
    run_bounded_loop,
)
from win_client.capture import is_black_frame


def test_parse_model_step_fenced_json_and_unsupported_rejection() -> None:
    step = parse_model_step('```json\n{"thought":"click ok","action_type":"CLICK_COORDINATE","parameters":{"x":10,"y":20}}\n```')
    assert step.action_type == "CLICK_COORDINATE"
    assert step.parameters == {"x": 10, "y": 20}

    bad = parse_model_step('{"action_type":"RUN_SHELL","parameters":{"cmd":"whoami"}}')
    assert bad.action_type == "DONE"
    assert "Rejected unsupported" in bad.parameters["message"]

    plain = parse_model_step("Your active window is VS Code.")
    assert plain.action_type == "DONE"
    assert plain.parameters["message"] == "Your active window is VS Code."


def test_bounded_loop_stops_on_waiting_approval_and_emergency_stop() -> None:
    seen: list[AgentStepRecord] = []
    history = run_bounded_loop(
        max_steps=5,
        plan_next=lambda i, h: parse_model_step('{"action_type":"CLICK_COORDINATE","parameters":{"x":1,"y":2}}'),
        execute_step=lambda i, p: AgentStepRecord(
            step_index=i,
            thought=p.thought,
            action_type=p.action_type,
            parameters=p.parameters,
            status="waiting_approval",
            observation="Needs approval",
        ),
        is_stopped=lambda: False,
        on_step=seen.append,
    )
    assert len(history) == 1
    assert history[0].status == "waiting_approval"
    assert len(seen) == 1

    stopped = run_bounded_loop(
        max_steps=5,
        plan_next=lambda i, h: parse_model_step("unused"),
        execute_step=lambda i, p: AgentStepRecord(i, "", p.action_type, {}, "completed"),
        is_stopped=lambda: True,
    )
    assert stopped[0].action_type == "STOPPED"


def test_build_agent_system_prompt_marks_untrusted_screen_data() -> None:
    prompt = build_agent_system_prompt("Chrome", "chrome.exe", ["Save", "Cancel"])
    assert "UNTRUSTED DATA" in prompt
    assert "Chrome" in prompt
    assert "Save, Cancel" in prompt


def test_is_black_frame_detection() -> None:
    black = Image.new("RGB", (32, 32), color=(0, 0, 0))
    white = Image.new("RGB", (32, 32), color=(255, 255, 255))
    assert is_black_frame(black) is True
    assert is_black_frame(white) is False
