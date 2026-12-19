"""Grounded screen perception models (Phase 3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class ScreenElement:
    element_id: str
    name: str
    control_type: int
    automation_id: str
    is_enabled: bool
    is_password: bool
    bounds: tuple[int, int, int, int] | None
    depth: int
    untrusted_input: bool = True


@dataclass(frozen=True)
class OcrTextRegion:
    text: str
    bounds: tuple[int, int, int, int]
    confidence: float
    untrusted_input: bool = True


@dataclass(frozen=True)
class ScreenObservation:
    observation_id: str
    timestamp: datetime
    window_title: str
    process_name: str
    hwnd: int
    dpi_scale: float
    elements: list[ScreenElement] = field(default_factory=list)
    ocr_regions: list[OcrTextRegion] = field(default_factory=list)
    structural_hash: str = ""
    ocr_available: bool = False


@dataclass(frozen=True)
class ElementMatch:
    found: bool
    source: str  # "uia_automation_id" | "uia_name" | "ocr" | "none"
    confidence: float
    bounds: tuple[int, int, int, int] | None
    center: tuple[int, int] | None
    matched_text: str = ""


@dataclass(frozen=True)
class StateChangeReport:
    changed: bool
    structural_changed: bool
    visual_changed: bool
    pixel_rms_diff: float
    added_elements: int
    removed_elements: int
