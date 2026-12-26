"""Unit tests for desktop-app priority, safe close_app, Bayesian recipe ranking, and Playwright DOM safety."""

from __future__ import annotations

from pathlib import Path

import pytest

from brain.skills.browser_agent import DomItem, PlaywrightDomAgent, format_dom_items
from brain.skills.dispatcher import MultiTaskDispatcher
from brain.skills.recipes import AppRecipeStore
from brain.skills.store import TaskSkillsStore


def test_desktop_app_takes_priority_over_website_for_discord(tmp_path: Path) -> None:
    opened_urls: list[str] = []
    launched_shortcuts: list[Path] = []
    discord_lnk = tmp_path / "Discord.lnk"
    discord_lnk.write_bytes(b"")

    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(
        store,
        url_opener=lambda u: opened_urls.append(u),
        installed_apps={"discord": discord_lnk},
        shortcut_launcher=lambda p: launched_shortcuts.append(p),
    )

    h1, r1, _ = disp.try_dispatch("open discord")
    assert h1 is True
    assert launched_shortcuts == [discord_lnk]
    assert opened_urls == []
    assert r1[0].kind == "open_app"

    h2, r2, _ = disp.try_dispatch("open discord website")
    assert h2 is True
    assert opened_urls == ["https://discord.com/app"]
    assert r2[0].kind == "open_url"


def test_close_app_graceful_and_blocks_protected_shells() -> None:
    closed_queries: list[str] = []

    def _fake_closer(q: str) -> tuple[int, list[str]]:
        closed_queries.append(q)
        return (1, ["app.py - Visual Studio Code"])

    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(store, window_closer=_fake_closer)

    h1, r1, summary = disp.try_dispatch("close vs code")
    assert h1 is True
    assert closed_queries == ["vs code"]
    assert r1[0].kind == "close_app"
    assert "Visual Studio Code" in summary

    h2, r2, _ = disp.try_dispatch("close powershell")
    assert h2 is True
    assert r2[0].status == "rejected"


def test_recipe_bayesian_ranking_and_failure_blacklist() -> None:
    store = AppRecipeStore(":memory:")
    bad = store.record_failure(app_name="Instagram", goal_pattern="open messages", error="not found")
    store.record_failure(app_name="Instagram", goal_pattern="open messages", error="not found")
    assert bad.app_name == "Instagram"
    # Blacklisted (0 ok, 2 fail)
    assert store.find_best_recipe(app_name="Instagram", goal="open messages") is None

    store.record_success(app_name="Instagram", goal_pattern="go to reels", steps=["CLICK_DOM:Reels"])
    store.record_success(app_name="Instagram", goal_pattern="go to reels", steps=["CLICK_DOM:Reels"])
    best = store.find_best_recipe(app_name="Instagram", goal="go to reels")
    assert best is not None
    assert best.goal_pattern == "go to reels"


def test_playwright_dom_agent_blocks_unsafe_url_and_formats_items() -> None:
    agent = PlaywrightDomAgent()
    with pytest.raises(ValueError):
        agent.navigate("file:///C:/Windows/System32/cmd.exe")
    with pytest.raises(ValueError):
        agent.navigate("javascript:alert(1)")

    txt = format_dom_items([DomItem(1, "button", "button", "Messages", 'button[aria-label="Messages"]')])
    assert '[1] <button> "Messages"' in txt
