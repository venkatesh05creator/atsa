"""Structured Windows UI Automation element-name actions (no blind pixel guessing)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional

from .emergency_stop import EmergencyStopController
from .input import InputResult, SafeInputController


@dataclass(frozen=True)
class MatchedElement:
    name: str
    control_type: str
    center_x: int
    center_y: int
    bounds: tuple[int, int, int, int]


def _flatten_nodes(node: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if node is None:
        return out
    if isinstance(node, dict):
        if node.get("is_password") or node.get("IsPassword"):
            return out
        out.append(node)
        for child in node.get("children") or []:
            out.extend(_flatten_nodes(child))
    elif hasattr(node, "name") and hasattr(node, "children"):
        if getattr(node, "is_password", False):
            return out
        bounds = getattr(node, "bounds", None) or getattr(node, "bounding_rect", None) or (0, 0, 0, 0)
        out.append(
            {
                "name": str(getattr(node, "name", "")),
                "control_type": str(getattr(node, "control_type", "")),
                "bounds": bounds,
                "is_password": False,
            }
        )
        for child in getattr(node, "children", []) or []:
            out.extend(_flatten_nodes(child))
    return out


def _normalize_bounds(raw: Any) -> tuple[int, int, int, int] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        left, top, right, bottom = (int(v) for v in raw)
        if right > left and bottom > top:
            return (left, top, right, bottom)
    if isinstance(raw, dict):
        try:
            left = int(raw["left"])
            top = int(raw["top"])
            right = int(raw["right"])
            bottom = int(raw["bottom"])
            if right > left and bottom > top:
                return (left, top, right, bottom)
        except (KeyError, TypeError, ValueError):
            return None
    return None


def find_element_by_name(
    name_query: str,
    *,
    screen_capture_authorized: bool,
    emergency_stop: EmergencyStopController,
    tree_provider: Callable[[], Any] | None = None,
) -> Optional[MatchedElement]:
    """Find a non-password UI element in the foreground window by case-insensitive name match."""
    if not screen_capture_authorized:
        raise PermissionError("Screen capture is OFF; cannot read UI elements by name (SEC_007).")
    if emergency_stop.is_stopped:
        raise RuntimeError("Emergency stop is active.")
    needle = name_query.strip().lower()
    if not needle:
        return None

    if tree_provider is not None:
        root = tree_provider()
    else:
        from .accessibility import read_foreground_accessibility_tree

        root = read_foreground_accessibility_tree(
            screen_capture_authorized=True,
            emergency_stop=emergency_stop,
            max_depth=4,
            max_nodes=120,
        )

    best: MatchedElement | None = None
    for node in _flatten_nodes(root):
        if node.get("is_password") or node.get("IsPassword"):
            continue
        el_name = str(node.get("name", "")).strip()
        if not el_name or needle not in el_name.lower():
            continue
        b = _normalize_bounds(node.get("bounds") or node.get("bounding_rect"))
        if b is None:
            continue
        left, top, right, bottom = b
        match = MatchedElement(
            name=el_name,
            control_type=str(node.get("control_type", "")),
            center_x=(left + right) // 2,
            center_y=(top + bottom) // 2,
            bounds=b,
        )
        if el_name.lower() == needle:
            return match
        if best is None:
            best = match
    return best


def click_element_by_name(
    name_query: str,
    *,
    input_ctrl: SafeInputController,
    emergency_stop: EmergencyStopController,
    screen_capture_authorized: bool,
    input_authorized: bool,
    execution_mode: Literal["dry_run", "live"] = "dry_run",
    tree_provider: Callable[[], Any] | None = None,
) -> InputResult:
    """Locate a UI element by name and click its center safely."""
    match = find_element_by_name(
        name_query,
        screen_capture_authorized=screen_capture_authorized,
        emergency_stop=emergency_stop,
        tree_provider=tree_provider,
    )
    if match is None:
        raise LookupError(f"No visible UI element matched '{name_query}'.")
    return input_ctrl.click_coordinate(
        match.center_x,
        match.center_y,
        input_authorized=input_authorized,
        execution_mode=execution_mode,
    )


def type_into_element_by_name(
    name_query: str,
    text: str,
    *,
    input_ctrl: SafeInputController,
    emergency_stop: EmergencyStopController,
    screen_capture_authorized: bool,
    input_authorized: bool,
    execution_mode: Literal["dry_run", "live"] = "dry_run",
    tree_provider: Callable[[], Any] | None = None,
) -> InputResult:
    """Focus a named UI element and type text into it safely."""
    click_element_by_name(
        name_query,
        input_ctrl=input_ctrl,
        emergency_stop=emergency_stop,
        screen_capture_authorized=screen_capture_authorized,
        input_authorized=input_authorized,
        execution_mode=execution_mode,
        tree_provider=tree_provider,
    )
    return input_ctrl.type_text(
        text,
        input_authorized=input_authorized,
        execution_mode=execution_mode,
    )
