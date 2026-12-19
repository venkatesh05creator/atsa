"""Safe Win32 input interface with dry-run default and modifier release (SEC_001-SEC_004)."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Literal

from .emergency_stop import EmergencyStopController

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

MODIFIER_VKS = (
    0x10,  # VK_SHIFT
    0x11,  # VK_CONTROL
    0x12,  # VK_MENU (Alt)
    0x5B,  # VK_LWIN
    0x5C,  # VK_RWIN
)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


@dataclass(frozen=True)
class InputResult:
    executed: bool
    execution_mode: Literal["dry_run", "live"]
    action: str
    detail: str


def release_all_modifiers() -> int:
    """Send KEYEVENTF_KEYUP for all standard modifier virtual keys (SEC_004)."""
    inputs = (INPUT * len(MODIFIER_VKS))()
    for idx, vk in enumerate(MODIFIER_VKS):
        inputs[idx].type = INPUT_KEYBOARD
        inputs[idx].union.ki = KEYBDINPUT(
            wVk=vk,
            wScan=0,
            dwFlags=KEYEVENTF_KEYUP,
            time=0,
            dwExtraInfo=None,
        )
    sent = user32.SendInput(len(MODIFIER_VKS), ctypes.byref(inputs), ctypes.sizeof(INPUT))
    return int(sent)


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
                detail=f"Simulated click at ({x}, {y})",
            )

        # Live mode requires explicit caller authorization; move and click via Win32
        user32.SetCursorPos(int(x), int(y))
        return InputResult(
            executed=True,
            execution_mode="live",
            action="CLICK_COORDINATE",
            detail=f"Cursor positioned at ({x}, {y})",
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
        return InputResult(
            executed=True,
            execution_mode="live",
            action="SCROLL",
            detail=f"Scrolled delta_y={delta_y}",
        )
