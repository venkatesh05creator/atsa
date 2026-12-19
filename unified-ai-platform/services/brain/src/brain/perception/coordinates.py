"""Display DPI scaling and coordinate transformations."""

from __future__ import annotations

import ctypes
import sys


def get_window_dpi_scale(hwnd: int = 0) -> float:
    """Return DPI scaling factor (e.g. 1.0 for 96 DPI, 1.25 for 120 DPI)."""
    if sys.platform != "win32":
        return 1.0
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if hwnd and hasattr(user32, "GetDpiForWindow"):
            dpi = int(user32.GetDpiForWindow(hwnd))
            if dpi > 0:
                return dpi / 96.0
        if hasattr(user32, "GetDpiForSystem"):
            dpi = int(user32.GetDpiForSystem())
            if dpi > 0:
                return dpi / 96.0
    except Exception:
        pass
    return 1.0


def logical_to_physical(x: float, y: float, dpi_scale: float) -> tuple[int, int]:
    scale = dpi_scale if dpi_scale > 0 else 1.0
    return (round(x * scale), round(y * scale))


def physical_to_logical(x: int, y: int, dpi_scale: float) -> tuple[float, float]:
    scale = dpi_scale if dpi_scale > 0 else 1.0
    return (x / scale, y / scale)


def window_to_screen(
    rel_x: int,
    rel_y: int,
    window_bounds: tuple[int, int, int, int],
) -> tuple[int, int]:
    left, top, _, _ = window_bounds
    return (left + rel_x, top + rel_y)


def element_center(bounds: tuple[int, int, int, int]) -> tuple[int, int]:
    left, top, right, bottom = bounds
    return ((left + right) // 2, (top + bottom) // 2)
