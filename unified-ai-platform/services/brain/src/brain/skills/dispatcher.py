"""Safe multi-command dispatcher for timers, alarms, daily tasks, websites, and allowlisted apps."""

from __future__ import annotations

import re
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus, urlparse

from .app_discovery import (
    discover_installed_apps,
    discover_uwp_apps,
    launch_discovered_app,
    launch_uwp_app,
)
from .store import TaskSkillsStore
from .window_control import close_windows_by_query

KNOWN_WEBSITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "mail": "https://mail.google.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "twitch": "https://www.twitch.tv",
    "discord": "https://discord.com/app",
    "telegram": "https://web.telegram.org",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "perplexity": "https://www.perplexity.ai",
    "openai": "https://openai.com",
    "wikipedia": "https://www.wikipedia.org",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
    "whatsapp": "https://web.whatsapp.com",
    "calendar": "https://calendar.google.com",
    "google calendar": "https://calendar.google.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "docs": "https://docs.google.com",
    "notion": "https://www.notion.so",
    "openrouter": "https://openrouter.ai",
}

ALLOWED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "mspaint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "settings": ["cmd.exe", "/c", "start", "ms-settings:"],
    "vscode": ["cmd.exe", "/c", "code"],
    "vs code": ["cmd.exe", "/c", "code"],
    "code": ["cmd.exe", "/c", "code"],
}


BLOCKED_SHELL_APPS: frozenset[str] = frozenset({
    "powershell", "pwsh", "cmd", "cmd.exe", "command prompt", "bash", "sh", "wsl",
    "regedit", "diskpart", "format", "shutdown",
})


@dataclass(frozen=True)
class ActionReceipt:
    kind: str  # "timer" | "alarm" | "todo" | "open_url" | "open_app" | "message_approval" | "rejected"
    status: str  # "completed" | "waiting_approval" | "rejected" | "error"
    detail: str
    recipient: str = ""
    message_text: str = ""


def is_safe_http_url(url: str) -> bool:
    """Allow strictly http:// and https:// URLs (blocks file://, javascript:, data:, etc.)."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _format_duration(seconds: int) -> str:
    if seconds % 3600 == 0:
        h = seconds // 3600
        return f"{h}h"
    if seconds % 60 == 0:
        m = seconds // 60
        return f"{m}m"
    m, s = divmod(seconds, 60)
    return f"{m}m {s}s" if m else f"{s}s"


def _parse_time_hhmm(text: str) -> str | None:
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text.lower())
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = m.group(3)
    if minute > 59:
        return None
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23):
        return None
    return f"{hour:02d}:{minute:02d}"


def _split_chained_commands(prompt: str) -> list[str]:
    """Split natural multi-command sentences without detaching 'In <app>, ...' prefixes."""
    stripped = re.sub(r"^(?:ok|okay|hey|asta)[,\s]+", "", prompt.strip(), flags=re.IGNORECASE).strip()
    # Keep "In WhatsApp, open Chandu" together by removing the comma after "In <app>"
    stripped = re.sub(r"\b(in\s+[a-zA-Z0-9\s]{1,25}),\s+", r"\1 ", stripped, flags=re.IGNORECASE)
    parts = re.split(
        r"\s*(?:;|\n|,?\s+\band\s+then\b|,?\s+\bthen\b|,?\s+\band\b|,)\s*",
        stripped,
        flags=re.IGNORECASE,
    )
    return [p.strip() for p in parts if p.strip()]


class MultiTaskDispatcher:
    """Parses and executes single or chained safe built-in assistant commands."""

    def __init__(
        self,
        store: TaskSkillsStore,
        *,
        url_opener: Callable[[str], object] | None = None,
        app_launcher: Callable[[list[str]], object] | None = None,
        installed_apps: dict[str, Path] | None = None,
        shortcut_launcher: Callable[[Path], object] | None = None,
        uwp_apps: dict[str, str] | None = None,
        uwp_launcher: Callable[[str], object] | None = None,
        window_closer: Callable[[str], tuple[int, list[str]]] | None = None,
    ) -> None:
        self._store = store
        self._open_url = url_opener or webbrowser.open
        self._launch_app = app_launcher or (lambda argv: subprocess.Popen(argv, close_fds=True))
        self.installed_apps: dict[str, Path] = (
            installed_apps if installed_apps is not None else discover_installed_apps()
        )
        self._launch_shortcut = shortcut_launcher or launch_discovered_app
        self.uwp_apps: dict[str, str] = (
            uwp_apps if uwp_apps is not None else (discover_uwp_apps() if installed_apps is None else {})
        )
        self._launch_uwp = uwp_launcher or launch_uwp_app
        self._close_window = window_closer or close_windows_by_query

    def try_dispatch(self, prompt: str) -> tuple[bool, list[ActionReceipt], str]:
        """Attempt to execute one or more safe built-in commands from prompt.

        Returns (handled, receipts, humanized_summary).
        """
        clauses = _split_chained_commands(prompt)
        receipts: list[ActionReceipt] = []
        for clause in clauses:
            r = self._dispatch_single(clause)
            if r is not None:
                receipts.append(r)

        if not receipts:
            return False, [], ""

        lines = [f"- {r.detail}" for r in receipts]
        if len(receipts) == 1:
            summary = receipts[0].detail
        else:
            summary = f"Done! I handled {len(receipts)} tasks:\n" + "\n".join(lines)
        return True, receipts, summary

    def _dispatch_single(self, clause: str) -> ActionReceipt | None:
        low = clause.lower().strip()

        # 0. Outbound message drafts (ALWAYS require explicit user approval per MESSAGE_SENDING)
        msg_m = re.search(
            r"^(?:also\s+)?(?:send\s+(?:a\s+)?message|message)\s+(?:to\s+)?([a-zA-Z0-9_.\s]{1,40}?)\s+(?:type(?:\s+these|\s+this)?|saying|say|with|:)\s+(.+?)(?:\s+and\s+send(?:\s+that\s+message)?)?$",
            clause.strip(),
            flags=re.IGNORECASE,
        )
        if msg_m:
            recipient = msg_m.group(1).strip(" .,:;")
            body_text = re.sub(r"\s+send\s+(?:that|the)\s+message\s*$", "", msg_m.group(2).strip(), flags=re.IGNORECASE).strip(" .\"'")
            if recipient and body_text:
                return ActionReceipt(
                    "message_approval",
                    "waiting_approval",
                    (
                        f"Paused before sending '{body_text}' to {recipient} — "
                        "sending messages requires your explicit approval in the Approvals tab."
                    ),
                    recipient=recipient,
                    message_text=body_text,
                )

        # Skip trailing confirmation-only clauses like "send that message"
        if re.fullmatch(r"(?:and\s+)?send\s+(?:that|the|it)(?:\s+message)?", low.strip()):
            return None

        # 0.5 Close application (graceful WM_CLOSE with critical-process protection)
        close_m = re.search(r"^(?:please\s+)?(?:close|quit|exit|terminate)\s+(.+)$", clause.strip(), flags=re.IGNORECASE)
        if close_m:
            target = close_m.group(1).strip(" .`'\"")
            t_low = target.lower()
            if t_low in BLOCKED_SHELL_APPS:
                return ActionReceipt("rejected", "rejected", f"Refusing to close protected system tool '{target}'.")
            if t_low in ("window", "tab", "this", "it"):
                return None
            count, titles = self._close_window(target)
            if count > 0:
                joined = ", ".join(titles[:3])
                return ActionReceipt("close_app", "completed", f"Sent close signal to {count} '{target}' window(s): {joined}.")
            return ActionReceipt("close_app", "completed", f"No open window matched '{target}'.")

        # 1. Timers
        if "cancel" in low and "timer" in low:
            n = self._store.cancel_running_timers()
            return ActionReceipt("timer", "completed", f"Cancelled {n} running timer(s).")

        if ("timer" in low) and any(w in low for w in ("set", "start", "create", "add")):
            m = re.search(
                r"(\d+)\s*(hour|hours|hr|hrs|minute|minutes|min|mins|second|seconds|sec|secs)\b",
                low,
            )
            if m:
                val = int(m.group(1))
                unit = m.group(2)
                if unit.startswith(("hour", "hr")):
                    secs = val * 3600
                elif unit.startswith(("min",)):
                    secs = val * 60
                else:
                    secs = val
                lbl_m = re.search(r"\bfor\s+(.+)$", clause, flags=re.IGNORECASE)
                label = lbl_m.group(1).strip(" .") if lbl_m else f"{_format_duration(secs)} timer"
                rec = self._store.create_timer(label=label, duration_seconds=secs)
                return ActionReceipt(
                    "timer",
                    "completed",
                    f"Started a {_format_duration(rec.duration_seconds)} timer for '{rec.label}'.",
                )

        if any(p in low for p in ("show timer", "list timer", "my timer")):
            timers = [t for t in self._store.list_timers() if t.status == "running"]
            if not timers:
                return ActionReceipt("timer", "completed", "You have no running timers right now.")
            desc = ", ".join(f"{t.label} ({_format_duration(t.duration_seconds)})" for t in timers)
            return ActionReceipt("timer", "completed", f"Running timers: {desc}.")

        # 2. Alarms
        if ("alarm" in low) and any(w in low for w in ("set", "create", "add", "wake")):
            hhmm = _parse_time_hhmm(low)
            if hhmm:
                recurrence = "daily" if "daily" in low or "every day" in low else "once"
                lbl_m = re.search(r"\b(?:for|called|named)\s+(.+)$", clause, flags=re.IGNORECASE)
                label = lbl_m.group(1).strip(" .") if lbl_m else f"Alarm {hhmm}"
                rec = self._store.create_alarm(label=label, time_hhmm=hhmm, recurrence=recurrence)
                return ActionReceipt(
                    "alarm",
                    "completed",
                    f"Set a {rec.recurrence} alarm for {rec.time_hhmm} ('{rec.label}').",
                )

        if any(p in low for p in ("show alarm", "list alarm", "my alarm")):
            alarms = self._store.list_alarms()
            if not alarms:
                return ActionReceipt("alarm", "completed", "You have no alarms set.")
            desc = ", ".join(f"{a.time_hhmm} ({a.label}, {a.recurrence})" for a in alarms)
            return ActionReceipt("alarm", "completed", f"Alarms: {desc}.")

        # 3. Daily Tasks / To-Do
        done_m = re.search(
            r"^(?:mark|complete|finish|check off)\s+(.+?)(?:\s+as\s+done|\s+done|\s+complete)?$",
            clause.strip(),
            flags=re.IGNORECASE,
        )
        if done_m and ("task" in low or "todo" in low or "done" in low or low.startswith(("mark ", "complete "))):
            target = re.sub(r"\b(?:from|in|my)\s+(?:daily\s+)?(?:tasks?|todos?)\b", "", done_m.group(1), flags=re.IGNORECASE).strip(" .")
            updated = self._store.complete_todo_by_query(target)
            if updated:
                return ActionReceipt("todo", "completed", f"Marked daily task '{updated.title}' as done.")
            return ActionReceipt("todo", "completed", f"Couldn't find an open task matching '{target}'.")

        add_m = re.search(
            r"^(?:add|remind me to|create task|todo:?)\s+(.+?)(?:\s+(?:to|in)\s+(?:my\s+)?(?:daily\s+)?(?:tasks?|to-?do(?:\s+list)?))?$",
            clause.strip(),
            flags=re.IGNORECASE,
        )
        if add_m and (
            "daily task" in low
            or "to-do" in low
            or "todo" in low
            or "my task" in low
            or low.startswith(("add task", "create task", "remind me to "))
        ):
            raw_title = add_m.group(1).strip(" .")
            raw_title = re.sub(r"^(?:task\s+|a\s+task\s+)", "", raw_title, flags=re.IGNORECASE).strip()
            if raw_title:
                rec = self._store.create_todo(title=raw_title)
                return ActionReceipt("todo", "completed", f"Added '{rec.title}' to your daily tasks.")

        if any(p in low for p in ("show my task", "list task", "my daily task", "show todo", "list todo")):
            todos = [t for t in self._store.list_todos() if not t.completed]
            if not todos:
                return ActionReceipt("todo", "completed", "Your daily task list is clear!")
            desc = ", ".join(t.title for t in todos[:10])
            return ActionReceipt("todo", "completed", f"Open daily tasks ({len(todos)}): {desc}.")

        # 4. Web & YouTube search skills
        yt_m = re.search(
            r"^(?:search\s+(?:for\s+)?(.+?)\s+on\s+youtube|search\s+youtube\s+(?:for\s+)?(.+))$",
            clause.strip(),
            flags=re.IGNORECASE,
        )
        if yt_m:
            q = (yt_m.group(1) or yt_m.group(2) or "").strip(" .`'\"")
            if q:
                url = f"https://www.youtube.com/results?search_query={quote_plus(q)}"
                self._open_url(url)
                return ActionReceipt("open_url", "completed", f"Searched YouTube for '{q}'.")

        gg_m = re.search(
            r"^(?:google\s+(.+)|search\s+(?:for\s+)?(.+?)\s+on\s+google|search\s+google\s+(?:for\s+)?(.+)|search\s+(?:the\s+web\s+)?for\s+(.+))$",
            clause.strip(),
            flags=re.IGNORECASE,
        )
        if gg_m:
            q = (gg_m.group(1) or gg_m.group(2) or gg_m.group(3) or gg_m.group(4) or "").strip(" .`'\"")
            if q:
                url = f"https://www.google.com/search?q={quote_plus(q)}"
                self._open_url(url)
                return ActionReceipt("open_url", "completed", f"Searched Google for '{q}'.")

        # Skip redundant "open a new tab" prefix when chained with "go to instagram.com"
        if re.fullmatch(r"(?:open\s+(?:a\s+)?new\s+tab|new\s+tab)", low.strip()):
            return None

        # 5. Open website / URL, allowlisted app, or discovered Windows installed app
        open_m = re.search(r"^(?:please\s+)?(?:open|launch|go to|visit)\s+(.+)$", clause.strip(), flags=re.IGNORECASE)
        if open_m:
            target = open_m.group(1).strip(" .`'\"")
            t_low = target.lower()

            # Block dangerous URI schemes explicitly
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", target) or t_low.startswith(("javascript:", "data:", "file:")):
                if is_safe_http_url(target):
                    self._open_url(target)
                    return ActionReceipt("open_url", "completed", f"Opened {target}.")
                return ActionReceipt(
                    "rejected",
                    "rejected",
                    f"Blocked unsafe URL scheme in '{target}'. Only http/https links are allowed.",
                )

            # Priority: 1. Installed Desktop App (.lnk) -> 2. Store/UWP App -> 3. Built-in Allowlist -> 4. Website fallback
            force_web = t_low.endswith((" website", " web", " in browser"))
            clean_key = re.sub(r"\s+(?:website|web|in browser)$", "", t_low).strip()

            if not force_web:
                if clean_key in self.installed_apps:
                    self._launch_shortcut(self.installed_apps[clean_key])
                    return ActionReceipt("open_app", "completed", f"Launched desktop app '{target}'.")

                if clean_key in self.uwp_apps:
                    self._launch_uwp(self.uwp_apps[clean_key])
                    return ActionReceipt("open_app", "completed", f"Launched Store app '{target}'.")

                if clean_key in ALLOWED_APPS:
                    argv = ALLOWED_APPS[clean_key]
                    self._launch_app(argv)
                    return ActionReceipt("open_app", "completed", f"Launched {target}.")

            if clean_key in KNOWN_WEBSITES:
                url = KNOWN_WEBSITES[clean_key]
                self._open_url(url)
                return ActionReceipt("open_url", "completed", f"Opened {target} ({url}).")

            # Bare domain like "instagram.com" or "docs.python.org"
            if re.match(r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(?:/[^\s]*)?$", target):
                url = f"https://{target}"
                if is_safe_http_url(url):
                    self._open_url(url)
                    return ActionReceipt("open_url", "completed", f"Opened {url}.")

            if t_low in BLOCKED_SHELL_APPS:
                return ActionReceipt(
                    "rejected",
                    "rejected",
                    f"Blocked '{target}': arbitrary shell/admin tools are not allowed.",
                )

            # Not a known app/URL or blocked shell — let the active-app Agent handle it
            # (e.g. "open Chandu" inside WhatsApp, "open inbox", "open first video").
            return None

        return None
