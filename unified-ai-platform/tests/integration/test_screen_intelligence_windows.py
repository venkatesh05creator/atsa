"""Integration tests for Phase 3 Windows WinRT OCR, DPI scale, and grounded perception."""

from datetime import datetime, timezone

import pytest
from PIL import Image, ImageDraw, ImageFont

from brain.perception.accessibility_parser import parse_accessibility_tree
from brain.perception.coordinates import get_window_dpi_scale
from brain.perception.identifier import identify_element
from brain.perception.models import ScreenObservation
from brain.perception.ocr import WindowsWinRtOcrBackend
from win_client.accessibility import read_foreground_accessibility_tree
from win_client.emergency_stop import EmergencyStopController
from win_client.window import get_active_window


def test_real_windows_dpi_and_ocr_pipeline() -> None:
    dpi = get_window_dpi_scale(0)
    assert dpi >= 1.0

    ocr = WindowsWinRtOcrBackend()
    if not ocr.is_available():
        pytest.skip("Windows WinRT OCR language pack not available on host")

    # Render a clean high-contrast image in memory for deterministic real OCR verification
    img = Image.new("RGB", (400, 120), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=36)
    draw.text((20, 30), "ASTA OK", fill=(0, 0, 0), font=font)

    regions = ocr.recognize_sync(img)
    assert len(regions) >= 1
    combined = " ".join(r.text for r in regions).upper()
    assert "ASTA" in combined or "OK" in combined

    # Combine with real Windows UIA observation
    stop = EmergencyStopController()
    win = get_active_window()
    uia_root = read_foreground_accessibility_tree(
        screen_capture_authorized=True,
        emergency_stop=stop,
        max_depth=1,
        max_nodes=10,
    )
    elements, shash = parse_accessibility_tree(uia_root)

    obs = ScreenObservation(
        observation_id="obs-real-1",
        timestamp=datetime.now(timezone.utc),
        window_title=win.title if win else "",
        process_name=win.process_name if win else "",
        hwnd=win.hwnd if win else 0,
        dpi_scale=dpi,
        elements=elements,
        ocr_regions=regions,
        structural_hash=shash,
        ocr_available=True,
    )
    match = identify_element(obs, text="ASTA")
    assert match.found is True
    assert match.source == "ocr"
