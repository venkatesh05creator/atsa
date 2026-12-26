"""Unit tests for SQLite TaskSkillsStore, MultiTaskDispatcher chaining, allowlists, and API endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from brain.server.app import create_app
from brain.server.auth import SessionAuthManager
from brain.skills.dispatcher import MultiTaskDispatcher, is_safe_http_url
from brain.skills.store import TaskSkillsStore


def test_store_crud_timers_alarms_todos() -> None:
    store = TaskSkillsStore(":memory:")

    tmr = store.create_timer(label="Tea", duration_seconds=300)
    assert len(store.list_timers()) == 1
    assert store.cancel_running_timers() == 1
    assert store.delete_timer(tmr.timer_id) is True

    alm = store.create_alarm(label="Wake up", time_hhmm="07:30", recurrence="daily")
    assert store.list_alarms()[0].enabled is True
    assert store.toggle_alarm(alm.alarm_id, False) is True
    assert store.list_alarms()[0].enabled is False
    assert store.delete_alarm(alm.alarm_id) is True

    todo = store.create_todo(title="Finish report", priority="high")
    assert store.list_todos()[0].completed is False
    assert store.complete_todo_by_query("report") is not None
    assert store.list_todos()[0].completed is True
    assert store.delete_todo(todo.todo_id) is True


def test_dispatcher_chains_multiple_commands_safely() -> None:
    opened_urls: list[str] = []
    launched_apps: list[list[str]] = []
    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(
        store,
        url_opener=lambda u: opened_urls.append(u),
        app_launcher=lambda argv: launched_apps.append(argv),
    )

    handled, receipts, summary = disp.try_dispatch(
        "open YouTube, set a 5 minute timer for tea, set a daily alarm for 7:30 am, and add study Python to daily tasks"
    )
    assert handled is True
    assert len(receipts) == 4
    assert opened_urls == ["https://www.youtube.com"]
    assert len(store.list_timers()) == 1
    assert store.list_alarms()[0].time_hhmm == "07:30"
    assert store.list_todos()[0].title == "study Python"
    assert "4 tasks" in summary


def test_dispatcher_blocks_unsafe_urls_and_unapproved_apps() -> None:
    opened_urls: list[str] = []
    launched_apps: list[list[str]] = []
    store = TaskSkillsStore(":memory:")
    disp = MultiTaskDispatcher(
        store,
        url_opener=lambda u: opened_urls.append(u),
        app_launcher=lambda argv: launched_apps.append(argv),
    )

    assert is_safe_http_url("https://github.com") is True
    assert is_safe_http_url("file:///C:/Windows/System32/cmd.exe") is False
    assert is_safe_http_url("javascript:alert(1)") is False

    handled, receipts, _ = disp.try_dispatch("open file:///C:/secret.txt; open javascript:alert(1); open powershell")
    assert handled is True
    assert len(receipts) == 3
    assert all(r.status == "rejected" for r in receipts)
    assert opened_urls == []
    assert launched_apps == []

    # In-app targets like "In WhatsApp, open Chandu" must NOT be rejected as unknown Windows apps
    handled_contact, receipts_contact, _ = disp.try_dispatch("In WhatsApp, open Chandu.")
    assert handled_contact is False
    assert receipts_contact == []


def test_supported_skills_endpoint() -> None:
    auth = SessionAuthManager(initial_token="sup-tok")
    app = create_app(auth_manager=auth)
    client = TestClient(app)
    resp = client.get("/api/skills/supported", headers={"Authorization": "Bearer sup-tok"})
    assert resp.status_code == 200
    data = resp.json()
    assert "whatsapp" in data["websites"]
    assert "notepad" in data["apps"]


def test_skills_and_windows_endpoints() -> None:
    auth = SessionAuthManager(initial_token="skills-tok")
    app = create_app(auth_manager=auth)
    client = TestClient(app)
    headers = {"Authorization": "Bearer skills-tok"}

    # Windows endpoint respects screen_capture_authorized=False
    w = client.get("/api/windows", headers=headers)
    assert w.status_code == 200
    assert w.json() == {"authorized": False, "windows": []}

    # Timers / Alarms / Todos CRUD
    t_resp = client.post("/api/skills/timers", json={"label": "Break", "duration_seconds": 60}, headers=headers)
    assert t_resp.status_code == 200
    assert len(client.get("/api/skills/timers", headers=headers).json()["timers"]) == 1

    a_resp = client.post("/api/skills/alarms", json={"label": "Standup", "time_hhmm": "10:00", "recurrence": "daily"}, headers=headers)
    assert a_resp.status_code == 200
    aid = a_resp.json()["alarm_id"]
    assert client.patch(f"/api/skills/alarms/{aid}", json={"enabled": False}, headers=headers).json()["updated"] is True

    td_resp = client.post("/api/skills/todos", json={"title": "Review PR", "priority": "normal"}, headers=headers)
    assert td_resp.status_code == 200
    tdid = td_resp.json()["todo_id"]
    assert client.patch(f"/api/skills/todos/{tdid}", json={"completed": True}, headers=headers).json()["updated"] is True

    # Chained task via /api/tasks hits built-in skills dispatcher
    chat_resp = client.post(
        "/api/tasks",
        json={"prompt": "set a 2 minute timer for stretch and add read Python docs to daily tasks"},
        headers=headers,
    )
    assert chat_resp.status_code == 200
    data = chat_resp.json()
    assert data["provider_id"] == "asta-skills"
    assert len(data["receipts"]) == 2


def test_parse_model_step_extracts_embedded_json_after_prose() -> None:
    from brain.orchestrator.agent_loop import parse_model_step

    raw = (
        "I'll open the Windows Start menu so I can search for WhatsApp.\n\n"
        '{"thought":"Press Windows key","action_type":"PRESS_KEY","parameters":{"key":"win"}}'
    )
    step = parse_model_step(raw)
    assert step.action_type == "PRESS_KEY"
    assert step.parameters == {"key": "win"}


def test_agent_mode_dispatches_open_whatsapp_and_records_experience() -> None:
    opened_urls: list[str] = []
    auth = SessionAuthManager(initial_token="agent-tok")
    app = create_app(auth_manager=auth)
    app.state.skills_dispatcher._open_url = lambda u: opened_urls.append(u)
    client = TestClient(app)
    headers = {"Authorization": "Bearer agent-tok"}

    resp = client.post("/api/agent/run", json={"goal": "open whatsapp"}, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "COMPLETED"
    assert opened_urls == ["https://web.whatsapp.com"]
    assert data["steps"][0]["action_type"] == "OPEN_URL"
    # Verify experience was recorded into user-visible memory
    mem = client.get("/api/memory", headers=headers).json()["entries"]
    assert any("open whatsapp" in e["content"].lower() for e in mem)


def test_ask_user_reads_question_field_instead_of_raw_json() -> None:
    from brain.orchestrator.agent_loop import ProposedStep, run_bounded_loop

    steps = run_bounded_loop(
        max_steps=3,
        plan_next=lambda _i, _h: ProposedStep(
            thought="Need clarification",
            action_type="ASK_USER",
            parameters={"question": "Which contact should I message?"},
            raw_response='{"action_type":"ASK_USER","parameters":{"question":"Which contact should I message?"}}',
        ),
        execute_step=lambda _i, _p: None,  # type: ignore[return-value]
        is_stopped=lambda: False,
    )
    assert len(steps) == 1
    assert steps[0].observation == "Which contact should I message?"
    assert not steps[0].observation.startswith("{")


def test_open_whatsapp_and_message_requires_mandatory_approval() -> None:
    opened_urls: list[str] = []
    auth = SessionAuthManager(initial_token="wa-tok")
    app = create_app(auth_manager=auth)
    app.state.skills_dispatcher._open_url = lambda u: opened_urls.append(u)
    client = TestClient(app)
    headers = {"Authorization": "Bearer wa-tok"}

    resp = client.post(
        "/api/agent/run",
        json={"goal": "open whatsapp and also message to venky type these where are you? and send that message"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert opened_urls == ["https://web.whatsapp.com"]
    assert data["state"] == "WAITING_FOR_APPROVAL"
    state = client.get("/api/state", headers=headers).json()
    assert len(state["pending_approvals"]) == 1
    assert state["pending_approvals"][0]["risk_category"] == "MANDATORY_APPROVAL"
