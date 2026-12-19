"""Screen state-change detection using UIA structural diff and Pillow RMS diff."""

from __future__ import annotations

from collections import Counter
import math
from typing import Optional

from PIL import Image, ImageChops

from .models import ScreenObservation, StateChangeReport


def compute_pixel_rms_diff(img_a: Image.Image, img_b: Image.Image) -> float:
    """Compute normalized RMS pixel difference between two RGB images."""
    a = img_a.convert("RGB")
    b = img_b.convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
    diff = ImageChops.difference(a, b)
    hist = diff.histogram()
    # 3 channels * 256 bins
    sq_sum = 0.0
    for channel in range(3):
        offset = channel * 256
        for val in range(256):
            sq_sum += (val * val) * hist[offset + val]
    num_pixels = a.size[0] * a.size[1] * 3
    return math.sqrt(sq_sum / max(num_pixels, 1))


def detect_state_change(
    before: ScreenObservation,
    after: ScreenObservation,
    *,
    image_before: Optional[Image.Image] = None,
    image_after: Optional[Image.Image] = None,
    visual_threshold: float = 2.0,
) -> StateChangeReport:
    structural_changed = before.structural_hash != after.structural_hash

    before_counts = Counter(
        (e.automation_id, e.name, e.bounds) for e in before.elements if not e.is_password
    )
    after_counts = Counter(
        (e.automation_id, e.name, e.bounds) for e in after.elements if not e.is_password
    )
    added = sum((after_counts - before_counts).values())
    removed = sum((before_counts - after_counts).values())

    rms = 0.0
    visual_changed = False
    if image_before is not None and image_after is not None:
        rms = compute_pixel_rms_diff(image_before, image_after)
        visual_changed = rms >= visual_threshold

    return StateChangeReport(
        changed=structural_changed or visual_changed,
        structural_changed=structural_changed,
        visual_changed=visual_changed,
        pixel_rms_diff=round(rms, 4),
        added_elements=added,
        removed_elements=removed,
    )
