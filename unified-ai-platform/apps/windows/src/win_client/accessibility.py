"""Bounded Windows UI Automation extraction with password exclusion (SEC_008)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import comtypes
import comtypes.client

from .emergency_stop import EmergencyStopController


@dataclass
class UIElementNode:
    name: str
    control_type: int
    automation_id: str
    is_enabled: bool
    is_password: bool
    bounds: tuple[int, int, int, int] | None = None
    children: list["UIElementNode"] = field(default_factory=list)


def _get_uia_client() -> Any:
    comtypes.CoInitialize()
    uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
    return comtypes.client.CreateObject(
        "{ff48dba4-60ef-4201-aa87-54103eef594e}",
        interface=uia_mod.IUIAutomation,
    )


def read_foreground_accessibility_tree(
    *,
    screen_capture_authorized: bool,
    emergency_stop: EmergencyStopController,
    max_depth: int = 3,
    max_nodes: int = 100,
) -> UIElementNode | None:
    """Read bounded UIA tree of foreground window, excluding password fields (SEC_008)."""
    emergency_stop.ensure_active()
    if not screen_capture_authorized:
        raise PermissionError("Accessibility tree read denied: screen_capture_authorized is False.")

    uia = _get_uia_client()
    root = None
    try:
        import ctypes

        hwnd = ctypes.WinDLL("user32", use_last_error=True).GetForegroundWindow()
        if hwnd:
            root = uia.ElementFromHandle(hwnd)
    except Exception:
        root = None
    if not root:
        root = uia.GetRootElement()
    if not root:
        return None

    walker = uia.ControlViewWalker
    count = 0

    def _walk(elem: Any, depth: int) -> UIElementNode | None:
        nonlocal count
        emergency_stop.ensure_active()
        if count >= max_nodes or depth > max_depth or not elem:
            return None
        count += 1

        try:
            is_pwd = bool(elem.CurrentIsPassword)
        except Exception:
            return None
        # SEC_008: Never extract password field names/values or descend into password controls
        if is_pwd:
            return UIElementNode(
                name="[REDACTED_PASSWORD_FIELD]",
                control_type=int(elem.CurrentControlType),
                automation_id="",
                is_enabled=bool(elem.CurrentIsEnabled),
                is_password=True,
                bounds=None,
                children=[],
            )

        rect = elem.CurrentBoundingRectangle
        node = UIElementNode(
            name=str(elem.CurrentName or ""),
            control_type=int(elem.CurrentControlType),
            automation_id=str(elem.CurrentAutomationId or ""),
            is_enabled=bool(elem.CurrentIsEnabled),
            is_password=False,
            bounds=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
        )

        if depth < max_depth and count < max_nodes:
            child = walker.GetFirstChildElement(elem)
            while child and count < max_nodes:
                cnode = _walk(child, depth + 1)
                if cnode is not None:
                    node.children.append(cnode)
                child = walker.GetNextSiblingElement(child)
        return node

    return _walk(root, 0)
