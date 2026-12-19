"""Loopback FastAPI + WebSocket server for Phase 1 protocol & policy verification."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationError

from ..memory.store import MemoryEngine
from ..policy.audit import AuditLogger
from ..policy.engine import PolicyEngine
from ..protocol.errors import ErrorCode, ProtocolError
from ..protocol.models import (
    ActionApproval,
    ActionType,
    ExecutionMode,
    MessageType,
    PairingState,
    PlatformType,
    PolicyDecisionType,
    SessionInfo,
    SUPPORTED_PROTOCOL_VERSION,
)
from ..protocol.state_machine import TaskState, TaskStateMachine
from ..protocol.validator import ProtocolValidator
from .auth import SessionAuthManager


class TaskSubmitBody(BaseModel):
    prompt: str


class ApprovalDecisionBody(BaseModel):
    approved: bool
    approved_by: str = "dashboard_user"


def _make_envelope(
    message_type: MessageType,
    session_id: str,
    device_id: str,
    correlation_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        "message_id": str(uuid.uuid4()),
        "protocol_version": SUPPORTED_PROTOCOL_VERSION,
        "message_type": message_type.value,
        "session_id": session_id,
        "device_id": device_id,
        "correlation_id": correlation_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }


def create_app(auth_manager: SessionAuthManager | None = None) -> FastAPI:
    """Create FastAPI app bound to loopback-safe protocol endpoints (no real OS actions)."""
    app = FastAPI(title="ASTA Control Brain (Phase 1-7)", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    auth = auth_manager or SessionAuthManager()
    validator = ProtocolValidator()
    policy = PolicyEngine()
    audit = AuditLogger()
    memory = MemoryEngine(":memory:")

    app.state.auth = auth
    app.state.audit = audit
    app.state.policy = policy
    app.state.memory = memory
    app.state.tasks: dict[str, TaskStateMachine] = {}
    app.state.pending_actions: dict[str, Any] = {}
    app.state.devices: dict[str, dict[str, Any]] = {}

    def _require_bearer(authorization: str | None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        if not auth.verify(token):
            raise HTTPException(status_code=401, detail="Invalid session token")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "protocol_version": SUPPORTED_PROTOCOL_VERSION, "mode": "dry_run"}

    @app.get("/api/state")
    async def get_state(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _require_bearer(authorization)
        return {
            "protocol_version": SUPPORTED_PROTOCOL_VERSION,
            "execution_mode": ExecutionMode.DRY_RUN.value,
            "devices": list(app.state.devices.values()),
            "tasks": [
                {
                    "task_id": sm.task_id,
                    "session_id": sm.session_id,
                    "state": sm.state.value,
                    "updated_at": sm.updated_at.isoformat(),
                }
                for sm in app.state.tasks.values()
            ],
            "pending_approvals": [
                {
                    "action_id": a.action_id,
                    "action_type": a.action_type.value,
                    "target_application": a.target_application,
                    "risk_category": a.risk_category.value,
                    "action_digest": a.action_digest,
                    "expiry": a.expiry.isoformat(),
                }
                for a in app.state.pending_actions.values()
            ],
            "audit_events": audit.events[-20:],
        }

    @app.post("/api/tasks")
    async def submit_task(
        body: TaskSubmitBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        task_id = f"task-{uuid.uuid4().hex[:8]}"
        sm = TaskStateMachine(task_id, "dashboard-session", str(uuid.uuid4()))
        sm.transition(TaskState.RECEIVED)
        sm.transition(TaskState.UNDERSTANDING)
        app.state.tasks[task_id] = sm
        audit.record("dashboard_task_submitted", {"task_id": task_id, "prompt_len": len(body.prompt)})
        return {"task_id": task_id, "state": sm.state.value}

    @app.post("/api/approvals/{action_id}/decide")
    async def decide_approval(
        action_id: str,
        body: ApprovalDecisionBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        pending = app.state.pending_actions.get(action_id)
        if pending is None:
            raise HTTPException(status_code=404, detail="Pending approval not found")
        now = datetime.now(timezone.utc)
        exp = pending.expiry if pending.expiry.tzinfo else pending.expiry.replace(tzinfo=timezone.utc)
        if now >= exp:
            app.state.pending_actions.pop(action_id, None)
            raise HTTPException(status_code=410, detail="Pending approval has expired")
        audit.record(
            "dashboard_approval_decision",
            {"action_id": action_id, "approved": body.approved, "approved_by": body.approved_by},
        )
        app.state.pending_actions.pop(action_id, None)
        return {
            "action_id": action_id,
            "approved": body.approved,
            "action_digest": pending.action_digest,
        }

    @app.get("/api/memory")
    async def list_memory(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _require_bearer(authorization)
        records = memory.retrieve()
        return {
            "entries": [
                {
                    "memory_id": r.memory_id,
                    "scope": r.scope,
                    "category": r.category,
                    "content": r.content,
                    "approved_by_user": r.approved_by_user,
                }
                for r in records
            ]
        }

    @app.delete("/api/memory/{memory_id}")
    async def delete_memory(
        memory_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"deleted": memory.delete(memory_id)}

    @app.post("/api/emergency-stop")
    async def trigger_emergency_stop(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        interrupted = []
        for sm in app.state.tasks.values():
            sm.interrupt("Dashboard emergency stop")
            interrupted.append(sm.task_id)
        cancelled_approvals = list(app.state.pending_actions.keys())
        app.state.pending_actions.clear()
        audit.record(
            "dashboard_emergency_stop",
            {"interrupted_tasks": interrupted, "cancelled_approvals": cancelled_approvals},
        )
        return {
            "status": "INTERRUPTED",
            "interrupted_tasks": interrupted,
            "cancelled_approvals": cancelled_approvals,
        }

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        session: SessionInfo | None = None

        try:
            while True:
                raw_text = await websocket.receive_text()
                try:
                    raw = json.loads(raw_text)
                except json.JSONDecodeError as exc:
                    err = ProtocolError(
                        ErrorCode.INVALID_ENVELOPE,
                        f"Malformed JSON frame: {exc.msg}",
                    )
                    audit.record("protocol_error", err.to_payload())
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.ERROR,
                            session.session_id if session else "unauthenticated",
                            "unknown",
                            err.correlation_id,
                            err.to_payload(),
                        )
                    )
                    continue
                try:
                    env = validator.validate_envelope(raw)
                except ProtocolError as err:
                    audit.record("protocol_error", err.to_payload())
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.ERROR,
                            session.session_id if session else "unauthenticated",
                            raw.get("device_id", "unknown") if isinstance(raw, dict) else "unknown",
                            err.correlation_id,
                            err.to_payload(),
                        )
                    )
                    continue

                if env.message_type == MessageType.AUTH_HELLO:
                    token = env.payload.get("token")
                    if not auth.verify(token):
                        err = ProtocolError(
                            ErrorCode.AUTH_FAILED,
                            "Invalid session token.",
                            correlation_id=env.correlation_id,
                        )
                        audit.record("auth_failed", {"device_id": env.device_id, "token": token})
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ERROR,
                                "unauthenticated",
                                env.device_id,
                                env.correlation_id,
                                err.to_payload(),
                            )
                        )
                        await websocket.close(code=4401)
                        return

                    session_id = str(uuid.uuid4())
                    try:
                        platform_str = env.payload.get("platform", PlatformType.TEST_FAKE.value)
                        platform_val = PlatformType(platform_str)
                        supported = [
                            ActionType(a)
                            for a in env.payload.get(
                                "supported_actions",
                                [ActionType.INSPECT_SCREEN.value, ActionType.GET_ACTIVE_WINDOW.value],
                            )
                        ]
                    except (TypeError, ValueError) as exc:
                        err = ProtocolError(
                            ErrorCode.INVALID_ENVELOPE,
                            f"Invalid AUTH_HELLO platform or supported_actions: {exc}",
                            correlation_id=env.correlation_id,
                        )
                        audit.record("auth_failed", err.to_payload())
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ERROR,
                                "unauthenticated",
                                env.device_id,
                                env.correlation_id,
                                err.to_payload(),
                            )
                        )
                        await websocket.close(code=4401)
                        return

                    session = SessionInfo(
                        session_id=session_id,
                        device_id=env.device_id,
                        platform=platform_val,
                        pairing_state=PairingState.PAIRED,
                        execution_mode=ExecutionMode.DRY_RUN,
                        supported_actions=supported,
                        authenticated=True,
                    )
                    audit.record("auth_success", {"session_id": session_id, "device_id": env.device_id})
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.AUTH_ACK,
                            session.session_id,
                            session.device_id,
                            env.correlation_id,
                            {"authenticated": True, "execution_mode": session.execution_mode.value},
                        )
                    )
                    continue

                if session is None or not session.authenticated:
                    err = ProtocolError(
                        ErrorCode.AUTH_REQUIRED,
                        "AUTH_HELLO required before sending protocol messages.",
                        correlation_id=env.correlation_id,
                    )
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.ERROR,
                            "unauthenticated",
                            env.device_id,
                            env.correlation_id,
                            err.to_payload(),
                        )
                    )
                    await websocket.close(code=4401)
                    return

                if env.message_type == MessageType.EMERGENCY_STOP:
                    for sm in app.state.tasks.values():
                        if sm.session_id == session.session_id:
                            sm.interrupt("Emergency stop activated")
                    for aid, act in list(app.state.pending_actions.items()):
                        if act.session_id == session.session_id:
                            app.state.pending_actions.pop(aid, None)
                    audit.record("emergency_stop", {"session_id": session.session_id})
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.TASK_STATE_UPDATE,
                            session.session_id,
                            session.device_id,
                            env.correlation_id,
                            {
                                "task_id": env.payload.get("task_id", "session"),
                                "session_id": session.session_id,
                                "state": TaskState.INTERRUPTED.value,
                                "previous_state": None,
                                "updated_at": datetime.now(timezone.utc).isoformat(),
                                "correlation_id": env.correlation_id,
                                "reason": "Emergency stop activated",
                            },
                        )
                    )
                    continue

                if env.message_type == MessageType.ACTION_PROPOSE:
                    try:
                        action = validator.validate_action(env.payload)
                        decision = policy.evaluate(action, session)
                        audit.record("policy_decision", decision.model_dump(mode="json"))

                        if decision.decision == PolicyDecisionType.DENY:
                            raise ProtocolError(
                                ErrorCode.POLICY_DENIED,
                                decision.reason,
                                correlation_id=env.correlation_id,
                            )

                        if decision.decision == PolicyDecisionType.REQUIRE_APPROVAL:
                            app.state.pending_actions[action.action_id] = action
                            await websocket.send_json(
                                _make_envelope(
                                    MessageType.TASK_STATE_UPDATE,
                                    session.session_id,
                                    session.device_id,
                                    env.correlation_id,
                                    {
                                        "task_id": action.action_id,
                                        "session_id": session.session_id,
                                        "state": TaskState.WAITING_FOR_APPROVAL.value,
                                        "previous_state": TaskState.POLICY_VALIDATION.value,
                                        "updated_at": datetime.now(timezone.utc).isoformat(),
                                        "correlation_id": env.correlation_id,
                                        "reason": f"approval_digest:{decision.required_approval_digest}",
                                    },
                                )
                            )
                            continue

                        # Phase 1: Dry-run simulated result only (no real OS action)
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ACTION_RESULT,
                                session.session_id,
                                session.device_id,
                                env.correlation_id,
                                {
                                    "action_id": action.action_id,
                                    "executed": False,
                                    "execution_mode": ExecutionMode.DRY_RUN.value,
                                    "status": "SIMULATED_OK",
                                },
                            )
                        )
                    except ProtocolError as err:
                        audit.record("action_rejected", err.to_payload())
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ERROR,
                                session.session_id,
                                session.device_id,
                                env.correlation_id,
                                err.to_payload(),
                            )
                        )
                    continue

                if env.message_type == MessageType.ACTION_APPROVAL:
                    try:
                        try:
                            approval = ActionApproval.model_validate(env.payload)
                        except ValidationError as exc:
                            raise ProtocolError(
                                ErrorCode.INVALID_ENVELOPE,
                                f"Invalid ACTION_APPROVAL payload: {exc.errors()[0]['msg']}",
                                correlation_id=env.correlation_id,
                            ) from exc
                        pending = app.state.pending_actions.get(approval.action_id)
                        if pending is None:
                            raise ProtocolError(
                                ErrorCode.INVALID_ENVELOPE,
                                f"No pending action found for action_id={approval.action_id}",
                                correlation_id=env.correlation_id,
                            )
                        decision = policy.evaluate(pending, session, approval=approval)
                        app.state.pending_actions.pop(approval.action_id, None)
                        audit.record("approval_verified", decision.model_dump(mode="json"))
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ACTION_RESULT,
                                session.session_id,
                                session.device_id,
                                env.correlation_id,
                                {
                                    "action_id": pending.action_id,
                                    "executed": False,
                                    "execution_mode": ExecutionMode.DRY_RUN.value,
                                    "status": "APPROVED_SIMULATED_OK",
                                },
                            )
                        )
                    except ProtocolError as err:
                        audit.record("approval_rejected", err.to_payload())
                        await websocket.send_json(
                            _make_envelope(
                                MessageType.ERROR,
                                session.session_id,
                                session.device_id,
                                env.correlation_id,
                                err.to_payload(),
                            )
                        )
                    continue

        except WebSocketDisconnect:
            return

    return app
