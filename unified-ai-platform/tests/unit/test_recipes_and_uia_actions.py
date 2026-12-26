"""Unit tests for AppRecipeStore, UIA element-name actions, and /api/skills/recipes endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from brain.skills.recipes import AppRecipeStore
from win_client.emergency_stop import EmergencyStopController
from win_client.input import SafeInputController
from win_client.uia_actions import (
    click_element_by_name,
    find_element_by_name,
    type_into_element_by_name,
)


def test_app_recipe_store_ranks_success_and_tracks_failure() -> None:
    store = AppRecipeStore(":memory:")
    r1 = store.record_success(
        app_name="WhatsApp",
        goal_pattern="message contact",
        steps=["CLICK_ELEMENT:Search", "TYPE_INTO_ELEMENT:Search"],
    )
    assert r1.success_count == 1
    assert r1.failure_count == 0

    r2 = store.record_success(
        app_name="WhatsApp",
        goal_pattern="message contact",
        steps=["CLICK_ELEMENT:Search", "TYPE_INTO_ELEMENT:Search", "PRESS_KEY:enter"],
    )
    assert r2.success_count == 2

    best = store.find_best_recipe(app_name="WhatsApp", goal="message venky")
    assert best is not None
    assert best.recipe_id == r1.recipe_id
    assert "PRESS_KEY:enter" in best.steps

    failed = store.record_failure(
        app_name="Notepad",
        goal_pattern="save file",
        error="Save button not found",
    )
    assert failed.failure_count == 1
    assert failed.last_error == "Save button not found"
    assert store.find_best_recipe(app_name="Notepad", goal="save file") is None
    assert store.delete_recipe(r1.recipe_id) is True


def test_uia_element_actions_redact_passwords_and_work_in_dry_run() -> None:
    fake_tree = {
        "name": "Root",
        "control_type": "Window",
        "bounds": (0, 0, 1000, 800),
        "children": [
            {
                "name": "Password box",
                "control_type": "Edit",
                "bounds": (10, 10, 200, 50),
                "is_password": True,
            },
            {
                "name": "Search chats",
                "control_type": "Edit",
                "bounds": (100, 60, 300, 100),
                "is_password": False,
            },
        ],
    }
    stop = EmergencyStopController()
    ctrl = SafeInputController(stop)

    # Denied when screen_capture_authorized=False
    with pytest.raises(PermissionError):
        find_element_by_name(
            "Search",
            screen_capture_authorized=False,
            emergency_stop=stop,
            tree_provider=lambda: fake_tree,
        )

    # Password fields are never matched (SEC_008)
    assert (
        find_element_by_name(
            "Password",
            screen_capture_authorized=True,
            emergency_stop=stop,
            tree_provider=lambda: fake_tree,
        )
        is None
    )

    match = find_element_by_name(
        "Search",
        screen_capture_authorized=True,
        emergency_stop=stop,
        tree_provider=lambda: fake_tree,
    )
    assert match is not None
    assert match.center_x == 200
    assert match.center_y == 80

    click_res = click_element_by_name(
        "Search",
        input_ctrl=ctrl,
        emergency_stop=stop,
        screen_capture_authorized=True,
        input_authorized=True,
        execution_mode="dry_run",
        tree_provider=lambda: fake_tree,
    )
    assert "Simulated" in click_res.detail

    type_res = type_into_element_by_name(
        "Search",
        "Venky",
        input_ctrl=ctrl,
        emergency_stop=stop,
        screen_capture_authorized=True,
        input_authorized=True,
        execution_mode="dry_run",
        tree_provider=lambda: fake_tree,
    )
    assert "Simulated" in type_res.detail


def test_recipes_rest_endpoints() -> None:
    auth = SessionAuthManager(initial_token="rcp-tok")
    app = create_app(auth_manager=auth)
    client = TestClient(app)
    headers = {"Authorization": "Bearer rcp-tok"}

    r = app.state.recipes_store.record_success(
        app_name="Edge",
        goal_pattern="open tab",
        steps=["PRESS_KEY:ctrl+t"],
    )
    listed = client.get("/api/skills/recipes", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["recipes"]) == 1
    assert listed.json()["recipes"][0]["recipe_id"] == r.recipe_id

    deleted = client.delete(f"/api/skills/recipes/{r.recipe_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
