"""Safe Win32 input interface with real 64-bit SendInput, dry-run default, and modifier release."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from typing import Literal

from .emergency_stop import EmergencyStopController

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WHEEL_DELTA = 120

MODIFIER_VKS = (
    0x10,  # VK_SHIFT
    0x11,  # VK_CONTROL
    0x12,  # VK_MENU (Alt)
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
)

KEY_NAME_TO_VK: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "space": 0x20,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _send_inputs(inputs: list[INPUT]) -> int:
    if not inputs:
        return 0
    arr = (INPUT * len(inputs))(*inputs)
    return int(user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(INPUT)))


@dataclass(frozen=True)
class InputResult:
    executed: bool
    execution_mode: Literal["dry_run", "live"]
    action: str
    detail: str


def release_all_modifiers() -> int:
    """Send KEYEVENTF_KEYUP for all standard modifier virtual keys (SEC_004)."""
    inputs = [
        INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUT_UNION(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
        )
        for vk in MODIFIER_VKS
    ]
    return _send_inputs(inputs)


class SafeInputController:
    """Executes pointer/keyboard actions only when authorized, active, and not in dry_run."""

    def __init__(self, emergency_stop: EmergencyStopController) -> None:
        self._emergency_stop = emergency_stop
        self._emergency_stop.register_callback(release_all_modifiers)

    def click_coordinate(
        self,
        x: int,
        y: int,
        *,
        button: Literal["left", "right"] = "left",
        input_authorized: bool,
        execution_mode: Literal["dry_run", "live"] = "dry_run",
    ) -> InputResult:
        self._emergency_stop.ensure_active()
        if not input_authorized:
            raise PermissionError("Input denied: input_authorized is False.")

        if execution_mode == "dry_run":
            return InputResult(
                executed=False,
                execution_mode="dry_run",
                action="CLICK_COORDINATE",
                detail=f"Simulated {button} click at ({x}, {y})",
            )

        user32.SetCursorPos(int(x), int(y))
        down_flag = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
        up_flag = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
        sent = _send_inputs([
            INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(0, 0, 0, down_flag, 0, 0))),
            INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(0, 0, 0, up_flag, 0, 0))),
        ])
        if sent != 2:
            raise RuntimeError(f"Win32 SendInput mouse click failed (sent={sent}/2).")
        return InputResult(
            executed=True,
            execution_mode="live",
            action="CLICK_COORDINATE",
            detail=f"Clicked {button} button at ({x}, {y})",
        )

    def type_text(
        self,
        text: str,
        *,
        input_authorized: bool,
        execution_mode: Literal["dry_run", "live"] = "dry_run",
        sensitive: bool = False,
    ) -> InputResult:
        self._emergency_stop.ensure_active()
        if not input_authorized:
            raise PermissionError("Input denied: input_authorized is False.")

        safe_detail = f"Simulated typing ({len(text)} chars)" if sensitive else f"Simulated typing {len(text)} chars"
        if execution_mode == "dry_run":
            return InputResult(
                executed=False,
                execution_mode="dry_run",
                action="TYPE_TEXT",
                detail=safe_detail,
            )

        inputs: list[INPUT] = []
        for ch in text:
            self._emergency_stop.ensure_active()
            code = ord(ch)
            inputs.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    union=_INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)),
                )
            )
            inputs.append(
                INPUT(
                    type=INPUT_KEYBOARD,
                    union=_INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)),
                )
            )
        sent = _send_inputs(inputs)
        if sent != len(inputs):
            raise RuntimeError(f"Win32 SendInput Unicode typing incomplete (sent={sent}/{len(inputs)}).")
        return InputResult(
            executed=True,
            execution_mode="live",
            action="TYPE_TEXT",
            detail=f"Typed {len(text)} chars",
        )

    def press_key(
        self,
        key_name: str,
        *,
        input_authorized: bool,
        execution_mode: Literal["dry_run", "live"] = "dry_run",
    ) -> InputResult:
        self._emergency_stop.ensure_active()
        if not input_authorized:
            raise PermissionError("Input denied: input_authorized is False.")

        if execution_mode == "dry_run":
            return InputResult(
                executed=False,
                execution_mode="dry_run",
                action="PRESS_KEY",
                detail=f"Simulated key press: {key_name}",
            )

        key_lower = key_name.strip().lower()
        vk = KEY_NAME_TO_VK.get(key_lower)
        if vk is None and len(key_lower) == 1:
            vk = int(user32.VkKeyScanW(ord(key_lower)) & 0xFF)
        if not vk:
            raise ValueError(f"Unsupported key_name: {key_name!r}")

        sent = _send_inputs([
            INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(vk, 0, 0, 0, 0))),
            INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0))),
        ])
        if sent != 2:
            raise RuntimeError(f"Win32 SendInput press_key failed (sent={sent}/2).")
        return InputResult(
            executed=True,
            execution_mode="live",
            action="PRESS_KEY",
            detail=f"Pressed key: {key_name}",
        )

    def scroll(
        self,
        delta_y: int,
        *,
        input_authorized: bool,
        execution_mode: Literal["dry_run", "live"] = "dry_run",
    ) -> InputResult:
        self._emergency_stop.ensure_active()
        if not input_authorized:
            raise PermissionError("Input denied: input_authorized is False.")

        if execution_mode == "dry_run":
            return InputResult(
                executed=False,
                execution_mode="dry_run",
                action="SCROLL",
                detail=f"Simulated scroll delta_y={delta_y}",
            )

        mouse_data = wintypes.DWORD(int(delta_y * WHEEL_DELTA) & 0xFFFFFFFF)
        sent = _send_inputs([
            INPUT(
                type=INPUT_MOUSE,
                union=_INPUT_UNION(mi=MOUSEINPUT(0, 0, mouse_data, MOUSEEVENTF_WHEEL, 0, 0)),
            )
        ])
        if sent != 1:
            raise RuntimeError(f"Win32 SendInput scroll failed (sent={sent}/1).")
        return InputResult(
            executed=True,
            execution_mode="live",
            action="SCROLL",
            detail=f"Scrolled delta_y={delta_y}",
        )
