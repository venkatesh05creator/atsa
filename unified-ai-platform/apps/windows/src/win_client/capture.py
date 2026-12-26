"""Permission-gated screen capture using mss + Pillow with black-screen fallback."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Optional

import mss
from PIL import Image, ImageGrab

from .emergency_stop import EmergencyStopController

_DPI_INITIALIZED = False


def _ensure_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness v2 so bounds match physical screen pixels."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    _DPI_INITIALIZED = True


def is_black_frame(image: Image.Image) -> bool:
    """Return True if all pixels in the RGB image are zero (black screen)."""
    rgb = image.convert("RGB")
    extrema = rgb.getextrema()
    return all(hi == 0 for (_, hi) in extrema)


@dataclass(frozen=True)
class CapturedFrame:
    width: int
    height: int
    region: tuple[int, int, int, int]
    image: Image.Image
    is_black: bool = False
    backend: str = "mss"


def capture_screen(
    *,
    screen_capture_authorized: bool,
    emergency_stop: EmergencyStopController,
    region: Optional[tuple[int, int, int, int]] = None,
    monitor_index: int = 1,
) -> CapturedFrame:
    """Capture primary monitor or explicit region only when explicitly authorized.

    Falls back to PIL.ImageGrab if mss fails or returns a black frame.
    Never writes raw frames to disk.
    """
    emergency_stop.ensure_active()
    if not screen_capture_authorized:
        raise PermissionError("Screen capture denied: screen_capture_authorized is False.")

    _ensure_dpi_awareness()

    if region is not None:
        left, top, width, height = region
        if width <= 0 or height <= 0:
            raise ValueError("Capture region width and height must be positive.")
        bbox = {"left": left, "top": top, "width": width, "height": height}
    else:
        bbox = None

    img: Optional[Image.Image] = None
    backend = "mss"
    final_region = (0, 0, 0, 0)

    try:
        with mss.MSS() as sct:
            if bbox is None:
                monitors = sct.monitors
                idx = monitor_index if 0 <= monitor_index < len(monitors) else 0
                bbox = monitors[idx]
            raw = sct.grab(bbox)
            emergency_stop.ensure_active()
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            final_region = (bbox["left"], bbox["top"], bbox["width"], bbox["height"])
    except Exception:
        img = None

    # Fallback to ImageGrab if mss failed or returned an all-black frame
    if img is None or is_black_frame(img):
        try:
            grab_bbox = (
                (bbox["left"], bbox["top"], bbox["left"] + bbox["width"], bbox["top"] + bbox["height"])
                if bbox is not None
                else None
            )
            fallback = ImageGrab.grab(bbox=grab_bbox, all_screens=False).convert("RGB")
            if img is None or not is_black_frame(fallback):
                img = fallback
                backend = "imagegrab"
                final_region = (
                    (bbox["left"], bbox["top"], bbox["width"], bbox["height"])
                    if bbox is not None
                    else (0, 0, fallback.width, fallback.height)
                )
        except Exception:
            if img is None:
                raise

    return CapturedFrame(
        width=img.width,
        height=img.height,
        region=final_region,
        image=img,
        is_black=is_black_frame(img),
        backend=backend,
    )
