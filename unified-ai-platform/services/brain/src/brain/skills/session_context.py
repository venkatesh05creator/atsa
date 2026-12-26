"""Lightweight multi-turn VoiceSessionContext for hands-free cross-app control."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass
class VoiceSessionContext:
    active_app: str = ""
    active_target: str = ""
    last_draft_text: str = ""
    pending_approval_id: str = ""

    def clear(self) -> None:
        self.active_app = ""
        self.active_target = ""
        self.last_draft_text = ""
        self.pending_approval_id = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "active_app": self.active_app,
            "active_target": self.active_target,
            "last_draft_text": self.last_draft_text,
            "pending_approval_id": self.pending_approval_id,
        }

    def update_from_receipts(self, receipts: list[Any], *, pending_approval_id: str = "") -> None:
        for r in receipts:
            kind = getattr(r, "kind", "")
            detail = str(getattr(r, "detail", "")).lower()
            if kind in ("open_url", "open_app"):
                for app_name in ("whatsapp", "youtube", "github", "gmail", "notepad", "calculator", "vscode", "edge", "chrome"):
                    if app_name in detail:
                        self.active_app = app_name
                        break
            elif kind == "message_approval":
                self.active_target = str(getattr(r, "recipient", ""))
                self.last_draft_text = str(getattr(r, "message_text", ""))
        if pending_approval_id:
            self.pending_approval_id = pending_approval_id


def classify_voice_control(text: str) -> str | None:
    """Classify hands-free voice session control phrases.

    Returns 'stop' | 'confirm' | 'cancel' | None.
    """
    low = re.sub(r"[^a-z0-9\s]", "", text.strip().lower()).strip()
    if low in ("stop listening", "stop voice", "mic off", "mute mic"):
        return "stop"
    if low in (
        "send that message",
        "send the message",
        "confirm send",
        "confirm",
        "yes send it",
        "approve",
        "send it",
    ):
        return "confirm"
    if low in (
        "cancel",
        "cancel that",
        "never mind",
        "nevermind",
        "deny",
        "dont send",
        "do not send",
        "abort",
    ):
        return "cancel"
    return None
