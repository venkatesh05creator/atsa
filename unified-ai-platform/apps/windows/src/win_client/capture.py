"""Permission-gated screen capture using mss + Pillow (SEC_007, Privacy)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import mss
from PIL import Image

from .emergency_stop import EmergencyStopController


@dataclass(frozen=True)
class CapturedFrame:
    width: int
    height: int
    region: tuple[int, int, int, int]
    image: Image.Image


def capture_screen(
    *,
    screen_capture_authorized: bool,
    emergency_stop: EmergencyStopController,
    region: Optional[tuple[int, int, int, int]] = None,
    monitor_index: int = 1,
) -> CapturedFrame:
    """Capture primary monitor or explicit region only when explicitly authorized.

    Fails closed with PermissionError if screen_capture_authorized is False.
    Never writes raw frames to disk.
    """
    emergency_stop.ensure_active()
    if not screen_capture_authorized:
        raise PermissionError("Screen capture denied: screen_capture_authorized is False.")

    with mss.MSS() as sct:
        if region is not None:
            left, top, width, height = region
            if width <= 0 or height <= 0:
                raise ValueError("Capture region width and height must be positive.")
            bbox = {"left": left, "top": top, "width": width, "height": height}
        else:
            monitors = sct.monitors
            idx = monitor_index if 0 <= monitor_index < len(monitors) else 0
            bbox = monitors[idx]

        raw = sct.grab(bbox)
        emergency_stop.ensure_active()
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        return CapturedFrame(
            width=raw.width,
            height=raw.height,
            region=(bbox["left"], bbox["top"], bbox["width"], bbox["height"]),
            image=img,
        )
