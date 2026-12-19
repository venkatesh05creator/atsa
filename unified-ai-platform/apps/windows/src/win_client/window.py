"""Windows 11 active window and process inspection via Win32 API."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


@dataclass(frozen=True)
class ActiveWindowInfo:
    hwnd: int
    title: str
    pid: int
    process_name: str
    bounds: tuple[int, int, int, int]
    is_minimized: bool


def _get_process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            full_path = buf.value
            return full_path.rsplit("\\", 1)[-1]
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_active_window() -> ActiveWindowInfo | None:
    """Return metadata for the current Win32 foreground window, or None if unavailable."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None

    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(max(length + 1, 1))
    user32.GetWindowTextW(hwnd, buf, length + 1)

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    is_minimized = bool(user32.IsIconic(hwnd))

    return ActiveWindowInfo(
        hwnd=int(hwnd),
        title=buf.value,
        pid=int(pid.value),
        process_name=_get_process_name(int(pid.value)),
        bounds=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
        is_minimized=is_minimized,
    )
