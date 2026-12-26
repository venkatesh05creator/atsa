"""Safe Win32 graceful window closing (WM_CLOSE) with critical-process protection."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

WM_CLOSE = 0x0010

PROTECTED_WINDOW_TOKENS: frozenset[str] = frozenset({
    "asta control dashboard",
    "program manager",
    "windows shell experience",
    "windows input experience",
    "task manager",
    "settings",
})


def close_windows_by_query(query: str) -> tuple[int, list[str]]:
    """Gracefully close visible Windows matching query via WM_CLOSE.

    Never kills system shells or the ASTA dashboard itself.
    Returns (closed_count, matched_titles).
    """
    needle = query.strip().lower()
    if not needle or len(needle) < 2:
        return (0, [])

    # Normalize common aliases (e.g. "vscode" -> "visual studio code")
    aliases: dict[str, tuple[str, ...]] = {
        "vscode": ("visual studio code", "vscode"),
        "vs code": ("visual studio code", "vscode"),
        "code": ("visual studio code",),
        "chrome": ("google chrome", "chrome"),
        "edge": ("microsoft edge", "edge"),
        "calc": ("calculator",),
        "explorer": ("file explorer",),
        "notepad": ("notepad",),
        "discord": ("discord",),
        "spotify": ("spotify",),
        "whatsapp": ("whatsapp",),
    }
    tokens = aliases.get(needle, (needle,))

    matched: list[str] = []
    try:
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            t_low = title.lower()
            if any(p in t_low for p in PROTECTED_WINDOW_TOKENS):
                return True
            if any(tok in t_low for tok in tokens):
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                matched.append(title)
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:  # noqa: BLE001
        return (0, [])

    return (len(matched), matched)
