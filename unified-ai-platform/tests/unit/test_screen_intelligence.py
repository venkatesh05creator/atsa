"""Unit tests for Phase 3 Screen Intelligence (parsing, coordinates, diff, identification)."""

from datetime import datetime, timezone
from types import SimpleNamespace

from PIL import Image, ImageDraw

from brain.perception.accessibility_parser import parse_accessibility_tree
from brain.perception.coordinates import (
    element_center,
    logical_to_physical,
    physical_to_logical,
    window_to_screen,
)
from brain.perception.diff import detect_state_change
from brain.perception.identifier import identify_element
from brain.perception.models import OcrTextRegion, ScreenObservation


def test_coordinate_transforms() -> None:
    assert logical_to_physical(100, 200, 1.5) == (150, 300)
    assert physical_to_logical(150, 300, 1.5) == (100.0, 200.0)
    assert window_to_screen(20, 30, (100, 50, 500, 450)) == (120, 80)
    assert element_center((10, 20, 50, 60)) == (30, 40)


def test_accessibility_parser_preserves_password_redaction() -> None:
    tree = SimpleNamespace(
        name="Login Dialog",
        control_type=50032,
        automation_id="login_dlg",
        is_enabled=True,
        is_password=False,
        bounds=(0, 0, 400, 300),
        children=[
            SimpleNamespace(
                name="Submit",
                control_type=50000,
                automation_id="btn_submit",
                is_enabled=True,
                is_password=False,
                bounds=(100, 200, 200, 240),
                children=[],
            ),
            SimpleNamespace(
                name="secret123",
                control_type=50004,
                automation_id="pwd_box",
                is_enabled=True,
                is_password=True,
                bounds=(100, 100, 300, 130),
                children=[],
            ),
        ],
    )
    elements, shash = parse_accessibility_tree(tree)
    assert len(elements) == 3
    assert elements[2].is_password is True
    assert elements[2].name == "[REDACTED_PASSWORD_FIELD]"
    assert elements[2].automation_id == ""
    assert elements[2].bounds is None
    assert len(shash) == 64


def test_grounded_element_identification_never_fabricates_unknown() -> None:
    tree = SimpleNamespace(
        name="Notepad",
        control_type=50032,
        automation_id="notepad_win",
        is_enabled=True,
        is_password=False,
        bounds=(0, 0, 800, 600),
        children=[
            SimpleNamespace(
                name="Save",
                control_type=50000,
                automation_id="btn_save",
                is_enabled=True,
                is_password=False,
                bounds=(10, 10, 90, 40),
                children=[],
            )
        ],
    )
    elements, shash = parse_accessibility_tree(tree)
    obs = ScreenObservation(
        observation_id="obs-1",
        timestamp=datetime.now(timezone.utc),
        window_title="Notepad",
        process_name="notepad.exe",
        hwnd=1234,
        dpi_scale=1.0,
        elements=elements,
        ocr_regions=[
            OcrTextRegion(text="File Edit Format", bounds=(5, 5, 150, 25), confidence=0.85)
        ],
        structural_hash=shash,
        ocr_available=True,
    )

    by_id = identify_element(obs, automation_id="btn_save")
    assert by_id.found is True
    assert by_id.confidence == 1.0
    assert by_id.center == (50, 25)

    by_ocr = identify_element(obs, text="Format")
    assert by_ocr.found is True
    assert by_ocr.source == "ocr"
    assert by_ocr.confidence == 0.85

    missing = identify_element(obs, text="NonExistentButton")
    assert missing.found is False
    assert missing.confidence == 0.0
    assert missing.center is None


def test_state_change_detection_structural_and_visual() -> None:
    img_a = Image.new("RGB", (64, 64), color=(255, 255, 255))
    img_b = Image.new("RGB", (64, 64), color=(255, 255, 255))
    draw = ImageDraw.Draw(img_b)
    draw.rectangle((10, 10, 40, 40), fill=(0, 0, 0))

    obs_a = ScreenObservation(
        observation_id="obs-a",
        timestamp=datetime.now(timezone.utc),
        window_title="App",
        process_name="app.exe",
        hwnd=1,
        dpi_scale=1.0,
        structural_hash="hash-1",
    )
    obs_b = ScreenObservation(
        observation_id="obs-b",
        timestamp=datetime.now(timezone.utc),
        window_title="App",
        process_name="app.exe",
        hwnd=1,
        dpi_scale=1.0,
        structural_hash="hash-1",
    )

    same = detect_state_change(obs_a, obs_b, image_before=img_a, image_after=img_a)
    assert same.changed is False
    assert same.pixel_rms_diff == 0.0

    visual = detect_state_change(obs_a, obs_b, image_before=img_a, image_after=img_b)
    assert visual.changed is True
    assert visual.visual_changed is True
    assert visual.pixel_rms_diff > 2.0
