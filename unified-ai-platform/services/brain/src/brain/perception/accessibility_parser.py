"""Accessibility tree parser preserving password masking (SEC_008)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import ScreenElement


def parse_accessibility_tree(root: Any) -> tuple[list[ScreenElement], str]:
    """Flatten a UIElementNode tree into ScreenElements and compute a structural hash.

    Password controls remain masked and are never indexed by name/automation_id.
    """
    if root is None:
        return [], hashlib.sha256(b"empty").hexdigest()

    elements: list[ScreenElement] = []
    counter = 0

    def _visit(node: Any, depth: int) -> None:
        nonlocal counter
        idx = counter
        counter += 1

        is_pwd = bool(getattr(node, "is_password", False))
        name = "[REDACTED_PASSWORD_FIELD]" if is_pwd else str(getattr(node, "name", "") or "")
        auto_id = "" if is_pwd else str(getattr(node, "automation_id", "") or "")
        bounds = None if is_pwd else getattr(node, "bounds", None)

        elements.append(
            ScreenElement(
                element_id=f"el-{idx}",
                name=name,
                control_type=int(getattr(node, "control_type", 0)),
                automation_id=auto_id,
                is_enabled=bool(getattr(node, "is_enabled", False)),
                is_password=is_pwd,
                bounds=tuple(bounds) if bounds is not None else None,
                depth=depth,
                untrusted_input=True,
            )
        )

        for child in getattr(node, "children", []) or []:
            _visit(child, depth + 1)

    _visit(root, 0)

    digest_payload = [
        (e.name, e.control_type, e.automation_id, e.is_enabled, e.bounds, e.depth)
        for e in elements
    ]
    structural_hash = hashlib.sha256(
        json.dumps(digest_payload, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return elements, structural_hash
