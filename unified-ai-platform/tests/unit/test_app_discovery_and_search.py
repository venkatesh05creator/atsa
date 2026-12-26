"""Unit tests for Windows Start Menu app discovery, Instagram/backtick URLs, search skills, and anti-hallucination prompt."""

from __future__ import annotations

from pathlib import Path

from brain.orchestrator.agent_loop import build_chat_system_prompt
from brain.skills.app_discovery import discover_installed_apps
from brain.skills.dispatcher import MultiTaskDispatcher
from brain.skills.store import TaskSkillsStore


def test_discover_installed_apps_filters_uninstallers_and_shells(tmp_path: Path) -> None:
    (tmp_path / "Spotify.lnk").write_bytes(b"")
    (tmp_path / "Uninstall Spotify.lnk").write_bytes(b"")
    (tmp_path / "PowerShell.lnk").write_bytes(b"")
    (tmp_path / "Command Prompt.lnk").write_bytes(b"")
    (tmp_path / "Discord.lnk").write_bytes(b"")

    found = discover_installed_apps(search_dirs=[tmp_path])
    assert "spotify" in found
    assert "discord" in found
    assert "uninstall spotify" not in found
    assert "powershell" not in found
    assert "command prompt" not in found


def test_dispatcher_opens_instagram_backticks_search_and_discovered_app(tmp_path: Path) -> None:
    opened_urls: list[str] = []
    launched_shortcuts: list[Path] = []
    fake_shortcut = tmp_path / "Spotify.lnk"
    fake_shortcut.write_bytes(b"")

    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(
        store,
        url_opener=lambda u: opened_urls.append(u),
        installed_apps={"spotify": fake_shortcut},
        shortcut_launcher=lambda p: launched_shortcuts.append(p),
    )

    h1, _, _ = disp.try_dispatch("open a new tab and go to `instagram.com`")
    assert h1 is True
    assert opened_urls[-1] == "https://instagram.com"

    h2, _, _ = disp.try_dispatch("open instagram")
    assert h2 is True
    assert opened_urls[-1] == "https://www.instagram.com"

    h3, _, _ = disp.try_dispatch("search cats on youtube")
    assert h3 is True
    assert "youtube.com/results?search_query=cats" in opened_urls[-1]

    h4, _, _ = disp.try_dispatch("google fastapi tutorial")
    assert h4 is True
    assert "google.com/search?q=fastapi+tutorial" in opened_urls[-1]

    h5, _, _ = disp.try_dispatch("open spotify")
    assert h5 is True
    assert launched_shortcuts == [fake_shortcut]

    h6, _, _ = disp.try_dispatch("open spotify website")
    assert h6 is True
    assert opened_urls[-1] == "https://open.spotify.com"


def test_dispatcher_launches_discovered_pc_app(tmp_path: Path) -> None:
    launched_shortcuts: list[Path] = []
    fake_shortcut = tmp_path / "Blender.lnk"
    fake_shortcut.write_bytes(b"")

    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(
        store,
        installed_apps={"blender": fake_shortcut},
        shortcut_launcher=lambda p: launched_shortcuts.append(p),
    )

    handled, receipts, _ = disp.try_dispatch("open blender")
    assert handled is True
    assert launched_shortcuts == [fake_shortcut]
    assert receipts[0].kind == "open_app"


def test_chat_system_prompt_has_anti_hallucination_guard() -> None:
    prompt = build_chat_system_prompt(screen_shared=False)
    assert "HONESTY RULE" in prompt
    assert "NEVER claim" in prompt
