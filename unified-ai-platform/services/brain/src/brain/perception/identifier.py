"""Grounded element identification with confidence scoring (no fabrication)."""

from __future__ import annotations

from .coordinates import element_center
from .models import ElementMatch, ScreenObservation


def identify_element(
    observation: ScreenObservation,
    *,
    automation_id: str | None = None,
    text: str | None = None,
) -> ElementMatch:
    """Locate an element strictly within grounded observation data.

    Returns found=False and confidence=0.0 if no grounded match exists.
    Never matches password-redacted fields.
    """
    if automation_id:
        for el in observation.elements:
            if el.is_password:
                continue
            if el.automation_id == automation_id and el.bounds is not None:
                return ElementMatch(
                    found=True,
                    source="uia_automation_id",
                    confidence=1.0,
                    bounds=el.bounds,
                    center=element_center(el.bounds),
                    matched_text=el.name,
                )

    if text:
        needle = text.strip().lower()
        if not needle:
            return ElementMatch(
                found=False,
                source="none",
                confidence=0.0,
                bounds=None,
                center=None,
                matched_text="",
            )
        # 1. Exact UIA name match
        for el in observation.elements:
            if el.is_password:
                continue
            if el.name.strip().lower() == needle and el.bounds is not None:
                return ElementMatch(
                    found=True,
                    source="uia_name",
                    confidence=0.9,
                    bounds=el.bounds,
                    center=element_center(el.bounds),
                    matched_text=el.name,
                )

        # 2. Substring UIA name match
        for el in observation.elements:
            if el.is_password:
                continue
            if needle in el.name.lower() and el.bounds is not None:
                return ElementMatch(
                    found=True,
                    source="uia_name",
                    confidence=0.75,
                    bounds=el.bounds,
                    center=element_center(el.bounds),
                    matched_text=el.name,
                )

        # 3. Grounded OCR text match
        for region in observation.ocr_regions:
            if needle in region.text.lower():
                return ElementMatch(
                    found=True,
                    source="ocr",
                    confidence=region.confidence,
                    bounds=region.bounds,
                    center=element_center(region.bounds),
                    matched_text=region.text,
                )

    return ElementMatch(
        found=False,
        source="none",
        confidence=0.0,
        bounds=None,
        center=None,
        matched_text="",
    )
