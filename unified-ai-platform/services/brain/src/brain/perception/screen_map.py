"""Compact Semantic Screen Map merging password-redacted UIA elements and WinRT OCR boxes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ScreenMapItem:
    item_id: int
    label: str
    center_x: int
    center_y: int
    source: str  # "uia" | "ocr"


def _bounds_center(raw: Any) -> tuple[int, int] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        left, top, right, bottom = (int(v) for v in raw)
        if right > left and bottom > top:
            return ((left + right) // 2, (top + bottom) // 2)
    return None


def build_screen_map(
    *,
    uia_elements: list[Any] | None = None,
    ocr_regions: list[Any] | None = None,
    max_items: int = 60,
) -> list[ScreenMapItem]:
    """Merge non-password UIA elements and OCR regions into a compact numbered map."""
    items: list[ScreenMapItem] = []
    seen: set[tuple[str, int, int]] = set()

    for el in uia_elements or []:
        if getattr(el, "is_password", False):
            continue
        label = str(getattr(el, "name", "")).strip()
        if not label:
            continue
        center = _bounds_center(getattr(el, "bounds", None) or getattr(el, "bounding_rect", None))
        if center is None:
            continue
        key = (label.lower(), center[0] // 20, center[1] // 20)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            ScreenMapItem(
                item_id=len(items) + 1,
                label=label[:60],
                center_x=center[0],
                center_y=center[1],
                source="uia",
            )
        )
        if len(items) >= max_items:
            return items

    for reg in ocr_regions or []:
        label = str(getattr(reg, "text", "")).strip()
        if not label:
            continue
        center = _bounds_center(getattr(reg, "bounds", None))
        if center is None:
            continue
        key = (label.lower(), center[0] // 20, center[1] // 20)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            ScreenMapItem(
                item_id=len(items) + 1,
                label=label[:60],
                center_x=center[0],
                center_y=center[1],
                source="ocr",
            )
        )
        if len(items) >= max_items:
            return items

    return items


def format_screen_map_for_prompt(items: list[ScreenMapItem]) -> str:
    """Format the Semantic Screen Map compactly for fast text or vision LLMs."""
    if not items:
        return ""
    lines = [f'[{it.item_id}] "{it.label}" ({it.center_x}, {it.center_y}) [{it.source}]' for it in items]
    return "\n".join(lines)


def resolve_screen_map_item(items: list[ScreenMapItem], item_id: int) -> ScreenMapItem | None:
    """Look up a verified ScreenMapItem by its 1-based item_id."""
    for it in items:
        if it.item_id == item_id:
            return it
    return None
