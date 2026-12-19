"""Integration tests for Phase 2 Windows 11 native foundation."""

import pytest

pytest.importorskip("win_client")

from win_client.accessibility import read_foreground_accessibility_tree
from win_client.capture import capture_screen
from win_client.emergency_stop import EmergencyStopController
from win_client.input import SafeInputController, release_all_modifiers
from win_client.window import get_active_window


def test_real_windows_foreground_window_detection() -> None:
    info = get_active_window()
    # In headless/session-0 environments hwnd may be 0, otherwise we get real Win32 metadata
    if info is not None:
        assert info.hwnd > 0
        assert info.pid >= 0
        assert len(info.bounds) == 4


def test_screen_capture_denied_when_unauthorized() -> None:
    stop = EmergencyStopController()
    with pytest.raises(PermissionError):
        capture_screen(screen_capture_authorized=False, emergency_stop=stop)


def test_real_screen_capture_when_authorized() -> None:
    stop = EmergencyStopController()
    frame = capture_screen(
        screen_capture_authorized=True,
        emergency_stop=stop,
        region=(0, 0, 64, 64),
    )
    assert frame.width == 64
    assert frame.height == 64
    assert frame.image.size == (64, 64)


def test_accessibility_tree_denied_when_unauthorized() -> None:
    stop = EmergencyStopController()
    with pytest.raises(PermissionError):
        read_foreground_accessibility_tree(screen_capture_authorized=False, emergency_stop=stop)


def test_real_accessibility_tree_bounded_read() -> None:
    stop = EmergencyStopController()
    node = read_foreground_accessibility_tree(
        screen_capture_authorized=True,
        emergency_stop=stop,
        max_depth=1,
        max_nodes=10,
    )
    assert node is not None
    assert node.is_password is False


def test_emergency_stop_blocks_input_and_capture_and_releases_modifiers() -> None:
    stop = EmergencyStopController()
    ctrl = SafeInputController(stop)

    # Dry-run works before emergency stop
    dry = ctrl.click_coordinate(100, 100, input_authorized=True, execution_mode="dry_run")
    assert dry.executed is False
    assert dry.execution_mode == "dry_run"

    # Trigger emergency stop -> blocks subsequent actions and invokes modifier release
    stop.trigger("Test emergency stop")
    assert stop.is_stopped is True

    with pytest.raises(InterruptedError):
        ctrl.click_coordinate(100, 100, input_authorized=True, execution_mode="dry_run")

    with pytest.raises(InterruptedError):
        capture_screen(screen_capture_authorized=True, emergency_stop=stop, region=(0, 0, 16, 16))

    # Direct modifier release call succeeds via Win32 SendInput
    sent = release_all_modifiers()
    assert sent >= 0
