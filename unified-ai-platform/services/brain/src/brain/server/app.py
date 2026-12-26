"""Loopback FastAPI + WebSocket server for Phase 1 protocol & policy verification."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import (
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from model_router.contracts import (
    ModelCapability,
    NoAvailableProviderError,
    ProviderRequest,
)
from model_router.http_adapters import GeminiAdapter, OpenAICompatibleAdapter
from model_router.router import ModelRouter
from pydantic import BaseModel, ValidationError

from ..memory.store import MemoryEngine
from ..orchestrator.agent_loop import (
    AgentStepRecord,
    build_agent_system_prompt,
    build_chat_system_prompt,
    parse_model_step,
    run_bounded_loop,
    scale_image_point,
)
from ..perception.screen_map import (
    ScreenMapItem,
    build_screen_map,
    format_screen_map_for_prompt,
    resolve_screen_map_item,
)
from ..policy.audit import AuditLogger
from ..policy.engine import PolicyEngine
from ..protocol.digest import compute_action_digest
from ..protocol.errors import ErrorCode, ProtocolError
from ..protocol.models import (
    SUPPORTED_PROTOCOL_VERSION,
    ActionApproval,
    ActionRequest,
    ActionType,
    ApprovalStatus,
    ExecutionMode,
    MandatoryApprovalReason,
    MessageType,
    PairingState,
    PermissionContext,
    PlatformType,
    PolicyDecisionType,
    RiskCategory,
    SessionInfo,
)
from ..protocol.state_machine import TaskState, TaskStateMachine
from ..protocol.validator import ProtocolValidator
from ..skills.browser_agent import (
    PlaywrightDomAgent,
    format_dom_items,
    is_playwright_available,
)
from ..skills.dispatcher import ALLOWED_APPS, KNOWN_WEBSITES, MultiTaskDispatcher
from ..skills.recipes import AppRecipeStore
from ..skills.session_context import VoiceSessionContext, classify_voice_control
from ..skills.store import TaskSkillsStore
from .auth import SessionAuthManager

logger = logging.getLogger(__name__)


class TaskSubmitBody(BaseModel):
    prompt: str


class ApprovalDecisionBody(BaseModel):
    approved: bool
    approved_by: str = "dashboard_user"


class ProviderRegisterBody(BaseModel):
    provider_id: str
    kind: str  # "gemini" | "openai_compatible"
    model_id: str
    base_url: str = ""
    api_key: str = ""
    is_free_tier: bool = True
    request_limit: int = 100


class ScreenPermissionBody(BaseModel):
    authorized: bool


class ExecutionModeBody(BaseModel):
    execution_mode: str  # "dry_run" | "live"
    confirmed: bool = False


class AgentRunBody(BaseModel):
    goal: str
    max_steps: int = 5
    include_screenshot: bool = True


class TimerCreateBody(BaseModel):
    label: str = "Timer"
    duration_seconds: int


class AlarmCreateBody(BaseModel):
    label: str = "Alarm"
    time_hhmm: str
    recurrence: str = "once"


class AlarmToggleBody(BaseModel):
    enabled: bool


class TodoCreateBody(BaseModel):
    title: str
    priority: str = "normal"


class TodoToggleBody(BaseModel):
    completed: bool


class BrowserNavigateBody(BaseModel):
    url: str


class BrowserActionBody(BaseModel):
    selector: str
    text: str = ""
    submit: bool = False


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
        "timestamp": datetime.now(UTC).isoformat(),
        "payload": payload,
    }


def create_app(auth_manager: SessionAuthManager | None = None) -> FastAPI:
    """Create FastAPI app bound to loopback-safe protocol endpoints (no real OS actions)."""
    app = FastAPI(title="ASTA Control Brain (Phase 1-7)", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    auth = auth_manager or SessionAuthManager()
    validator = ProtocolValidator()
    policy = PolicyEngine()
    audit = AuditLogger()
    memory = MemoryEngine(":memory:")
    skills_store = TaskSkillsStore(":memory:")
    recipes_store = AppRecipeStore(":memory:")
    voice_ctx = VoiceSessionContext()
    skills_dispatcher = MultiTaskDispatcher(skills_store)

    app.state.auth = auth
    app.state.audit = audit
    app.state.policy = policy
    app.state.memory = memory
    app.state.skills_store = skills_store
    app.state.recipes_store = recipes_store
    app.state.voice_ctx = voice_ctx
    app.state.browser_agent = PlaywrightDomAgent(headless=False, channel="msedge")
    app.state.skills_dispatcher = skills_dispatcher
    app.state.router = ModelRouter()
    provider_meta: list[dict[str, Any]] = []
    tasks: dict[str, TaskStateMachine] = {}
    task_summaries: dict[str, str] = {}
    action_to_task: dict[str, str] = {}
    pending_actions: dict[str, Any] = {}
    devices: dict[str, dict[str, Any]] = {}
    ws_clients: set[WebSocket] = set()
    chat_history: list[dict[str, str]] = []

    app.state.provider_meta = provider_meta
    app.state.screen_capture_authorized = False
    app.state.vision_disabled = False
    app.state.execution_mode = ExecutionMode.DRY_RUN
    app.state.tasks = tasks
    app.state.task_summaries = task_summaries
    app.state.action_to_task = action_to_task
    app.state.pending_actions = pending_actions
    app.state.devices = devices
    app.state.ws_clients = ws_clients
    app.state.chat_history = chat_history

    # Auto-register providers in speed-first priority order:
    # 1. Groq (sub-second LPU) -> 2. Gemini -> 3. OpenRouter -> 4. Grok (xAI) -> 5. Ollama (local)
    def _auto_reg_openai(
        pid: str,
        base_url: str,
        model_id: str,
        api_key: str,
        *,
        is_free: bool = True,
        supports_vision: bool = True,
        limit: int = 200,
    ) -> None:
        adp = OpenAICompatibleAdapter(
            provider_id=pid,
            base_url=base_url,
            model_id=model_id,
            api_key=api_key,
            is_free_tier=is_free,
            supports_vision=supports_vision,
        )
        app.state.router.register_provider(adp, request_limit=limit)
        provider_meta.append(
            {
                "provider_id": pid,
                "kind": "openai_compatible",
                "model_id": model_id,
                "is_free_tier": is_free,
                "authenticated": adp.authenticated,
            }
        )

    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        _auto_reg_openai(
            "groq-fast",
            "https://api.groq.com/openai/v1",
            os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
            groq_key,
            supports_vision=False,
            limit=300,
        )

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        gem_model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip()
        gem_adapter = GeminiAdapter(
            provider_id="gemini-free",
            model_id=gem_model,
            api_key=gemini_key,
            is_free_tier=True,
        )
        app.state.router.register_provider(gem_adapter, request_limit=200)
        provider_meta.append(
            {
                "provider_id": "gemini-free",
                "kind": "gemini",
                "model_id": gem_model,
                "is_free_tier": True,
                "authenticated": gem_adapter.authenticated,
            }
        )

    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        _auto_reg_openai(
            "openrouter-free",
            "https://openrouter.ai/api/v1",
            os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip(),
            openrouter_key,
            limit=200,
        )

    grok_key = os.environ.get("GROK_API_KEY", "").strip()
    if grok_key:
        _auto_reg_openai(
            "grok-xai",
            "https://api.x.ai/v1",
            os.environ.get("GROK_MODEL", "grok-2-latest").strip(),
            grok_key,
            is_free=True,
            limit=200,
        )

    ollama_host = os.environ.get("OLLAMA_HOST", "").strip()
    if ollama_host:
        _auto_reg_openai(
            "ollama-local",
            f"{ollama_host.rstrip('/')}/v1",
            os.environ.get("OLLAMA_MODEL", "llama3.2:3b").strip(),
            "",
            is_free=True,
            limit=10000,
        )

    def _collect_screen_context(
        *,
        include_screenshot: bool = True,
        include_ocr: bool = True,
    ) -> dict[str, Any]:
        """Collect permitted active-window, UIA, OCR, and optional screenshot context."""
        ctx: dict[str, Any] = {
            "screen_shared": app.state.screen_capture_authorized,
            "window_title": "",
            "process_name": "",
            "element_names": [],
            "ocr_text": "",
            "image_base64": "",
            "screen_width": 0,
            "screen_height": 0,
            "image_width": 0,
            "image_height": 0,
            "screen_map": [],
            "screen_map_text": "",
        }
        try:
            # pyrefly: ignore[missing-import]
            from win_client.window import get_active_window

            win = get_active_window()
            if win is not None:
                ctx["window_title"] = win.title
                ctx["process_name"] = win.process_name
        except Exception as exc:  # noqa: BLE001
            logger.debug("Active window lookup skipped: %s", exc)

        if not app.state.screen_capture_authorized:
            return ctx

        try:
            # pyrefly: ignore[missing-import]
            from win_client.accessibility import read_foreground_accessibility_tree

            # pyrefly: ignore[missing-import]
            from win_client.emergency_stop import EmergencyStopController

            from ..perception.accessibility_parser import parse_accessibility_tree

            stop = EmergencyStopController()
            uia_root = read_foreground_accessibility_tree(
                screen_capture_authorized=True,
                emergency_stop=stop,
                max_depth=4,
                max_nodes=80,
            )
            uia_els, _ = parse_accessibility_tree(uia_root)
            ctx["element_names"] = [e.name for e in uia_els if not e.is_password and e.name]
        except Exception as exc:  # noqa: BLE001
            uia_els = []
            logger.debug("UIA tree read skipped: %s", exc)

        ocr_regions: list[Any] = []
        if include_screenshot or include_ocr:
            try:
                # pyrefly: ignore[missing-import]
                from win_client.capture import capture_screen

                # pyrefly: ignore[missing-import]
                from win_client.emergency_stop import EmergencyStopController

                stop = EmergencyStopController()
                frame = capture_screen(
                    screen_capture_authorized=True, emergency_stop=stop
                )
                if not frame.is_black:
                    img = frame.image
                    if include_ocr:
                        try:
                            from ..perception.ocr import WindowsWinRtOcrBackend

                            ocr = WindowsWinRtOcrBackend()
                            if ocr.is_available():
                                ocr_regions = ocr.recognize_sync(img)
                                ctx["ocr_text"] = " | ".join(
                                    r.text for r in ocr_regions[:40] if r.text.strip()
                                )
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("OCR skipped: %s", exc)
                    if include_screenshot:
                        ctx["screen_width"] = img.width
                        ctx["screen_height"] = img.height
                        scaled = img
                        if scaled.width > 640:
                            scaled = scaled.resize(
                                (640, max(1, int(scaled.height * (640 / scaled.width))))
                            )
                        ctx["image_width"] = scaled.width
                        ctx["image_height"] = scaled.height
                        buf = io.BytesIO()
                        scaled.save(buf, format="JPEG", quality=55)
                        ctx["image_base64"] = base64.b64encode(buf.getvalue()).decode(
                            "ascii"
                        )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Screen capture skipped: %s", exc)

        screen_map_items = build_screen_map(
            uia_elements=uia_els if "uia_els" in locals() else [],
            ocr_regions=ocr_regions,
            max_items=60,
        )
        ctx["screen_map"] = screen_map_items
        ctx["screen_map_text"] = format_screen_map_for_prompt(screen_map_items)
        return ctx

    def _needs_screen_context(prompt: str) -> bool:
        """Only run heavy UIA/OCR/screenshot capture when the prompt actually references the screen."""
        low = prompt.lower()
        triggers = (
            "screen",
            "window",
            "page",
            "tab",
            "click",
            "read",
            "button",
            "icon",
            "look",
            "see",
            "visible",
            "shown",
            "display",
            "what's on",
            "what is on",
            "describe",
            "check",
            "find",
            "where",
            "desktop",
            "app",
            "browser",
        )
        return any(t in low for t in triggers)

    def _route_with_vision_fallback(
        *,
        prompt: str,
        system_context: str,
        image_base64: str,
    ):
        """Try VISION when an image is attached; remember failures to avoid repeating slow timeouts."""
        hist = tuple(app.state.chat_history[-10:])
        if image_base64 and not app.state.vision_disabled:
            try:
                return app.state.router.route(
                    ProviderRequest(
                        prompt=prompt,
                        required_capability=ModelCapability.VISION,
                        context_summary=system_context,
                        image_base64=image_base64,
                        history=hist,
                    )
                )
            except NoAvailableProviderError:
                app.state.vision_disabled = True
        return app.state.router.route(
            ProviderRequest(
                prompt=prompt,
                required_capability=ModelCapability.TEXT_PLANNING,
                context_summary=system_context,
                history=hist,
            )
        )

    async def _broadcast_update(
        task_id: str,
        state_val: str,
        reason: str = "",
        previous_state: str | None = None,
        correlation_id: str = "dashboard",
    ) -> None:
        if not app.state.ws_clients:
            return
        msg = _make_envelope(
            MessageType.TASK_STATE_UPDATE,
            "dashboard-session",
            "brain-server",
            correlation_id,
            {
                "task_id": task_id,
                "session_id": "dashboard-session",
                "state": state_val,
                "previous_state": previous_state,
                "updated_at": datetime.now(UTC).isoformat(),
                "correlation_id": correlation_id,
                "reason": reason,
            },
        )
        dead: list[WebSocket] = []
        for ws in list(app.state.ws_clients):
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            app.state.ws_clients.discard(ws)

    def _require_bearer(authorization: str | None) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        if not auth.verify(token):
            raise HTTPException(status_code=401, detail="Invalid session token")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "protocol_version": SUPPORTED_PROTOCOL_VERSION,
            "mode": "dry_run",
        }

    @app.get("/api/local-session")
    async def local_session(request: Request) -> dict[str, str]:
        """Issue the ephemeral session token automatically for local dev loopback only."""
        if os.environ.get("ASTA_LOCAL_AUTO_AUTH", "").strip() != "1":
            raise HTTPException(
                status_code=403, detail="Automatic local session bootstrap is disabled."
            )
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost"):
            raise HTTPException(
                status_code=403,
                detail="Local session bootstrap is restricted to loopback.",
            )
        return {"token": auth.token}

    @app.get("/api/state")
    async def get_state(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return {
            "protocol_version": SUPPORTED_PROTOCOL_VERSION,
            "execution_mode": app.state.execution_mode.value,
            "screen_capture_authorized": app.state.screen_capture_authorized,
            "devices": list(app.state.devices.values()),
            "tasks": [
                {
                    "task_id": sm.task_id,
                    "session_id": sm.session_id,
                    "state": sm.state.value,
                    "updated_at": sm.updated_at.isoformat(),
                    "summary": app.state.task_summaries.get(sm.task_id)
                    or sm.verification_evidence,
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
        corr_id = str(uuid.uuid4())
        sm = TaskStateMachine(task_id, "dashboard-session", corr_id)
        sm.transition(TaskState.RECEIVED)
        sm.transition(TaskState.UNDERSTANDING)
        sm.transition(TaskState.CONTEXT_COLLECTION)
        sm.transition(TaskState.PERCEPTION)
        sm.transition(TaskState.PLANNING)
        sm.transition(TaskState.POLICY_VALIDATION)
        app.state.tasks[task_id] = sm

        # Handle hands-free voice confirm / cancel for an active pending draft
        voice_cmd = classify_voice_control(body.prompt)
        if (
            voice_cmd in ("confirm", "cancel")
            and app.state.voice_ctx.pending_approval_id
        ):
            aid = app.state.voice_ctx.pending_approval_id
            pending = app.state.pending_actions.pop(aid, None)
            linked = app.state.action_to_task.pop(aid, None)
            recipient = app.state.voice_ctx.active_target or "recipient"
            draft = app.state.voice_ctx.last_draft_text
            app.state.voice_ctx.pending_approval_id = ""
            if pending is not None:
                approved = voice_cmd == "confirm"
                audit.record(
                    "voice_approval_decision",
                    {"action_id": aid, "approved": approved, "recipient": recipient},
                )
                if linked and linked in app.state.tasks:
                    lsm = app.state.tasks[linked]
                    if lsm.state == TaskState.WAITING_FOR_APPROVAL:
                        if approved:
                            lsm.transition(TaskState.EXECUTING, policy_approved=True)
                            lsm.transition(TaskState.OBSERVING)
                            lsm.transition(TaskState.VERIFYING)
                            lsm.transition(
                                TaskState.COMPLETED,
                                verification_evidence=f"Confirmed by voice for {recipient}",
                            )
                        else:
                            lsm.transition(
                                TaskState.CANCELLED, reason="Cancelled by voice"
                            )
                evidence = (
                    f"Confirmed! Approved sending '{draft}' to {recipient} (execution mode: {app.state.execution_mode.value})."
                    if approved
                    else f"Okay, I cancelled the message to {recipient}."
                )
                sm.transition(TaskState.EXECUTING, policy_approved=True)
                sm.transition(TaskState.OBSERVING)
                sm.transition(TaskState.VERIFYING)
                sm.transition(TaskState.COMPLETED, verification_evidence=evidence)
                app.state.task_summaries[task_id] = evidence
                await _broadcast_update(
                    task_id,
                    sm.state.value,
                    evidence,
                    TaskState.VERIFYING.value,
                    corr_id,
                )
                return {
                    "task_id": task_id,
                    "state": sm.state.value,
                    "summary": evidence,
                    "provider_id": "asta-voice",
                    "model_id": "confirm",
                    "screen_shared": False,
                    "active_window": "",
                }

        lower = body.prompt.strip().lower()
        mandatory_reason: MandatoryApprovalReason | None = None
        if any(k in lower for k in ("pay", "purchase", "buy")):
            mandatory_reason = MandatoryApprovalReason.PAYMENTS
        elif any(k in lower for k in ("email", "mail")):
            mandatory_reason = MandatoryApprovalReason.EMAIL_SENDING
        elif any(k in lower for k in ("delete", "remove", "rm ")):
            mandatory_reason = MandatoryApprovalReason.DESTRUCTIVE_FILE_OPERATIONS
        elif "install" in lower:
            mandatory_reason = MandatoryApprovalReason.SOFTWARE_INSTALLATION

        if mandatory_reason is not None:
            now = datetime.now(UTC)
            raw_act: dict[str, Any] = {
                "action_id": f"act-{uuid.uuid4().hex[:8]}",
                "session_id": "dashboard-session",
                "device_id": "dashboard-web",
                "protocol_version": SUPPORTED_PROTOCOL_VERSION,
                "action_type": ActionType.CLICK_ELEMENT.value,
                "target_application": "DashboardTask",
                "target_window": None,
                "target_element": body.prompt[:80],
                "parameters": {"prompt": body.prompt},
                "permission_context": PermissionContext(
                    granted_scopes=["input.write"],
                    screen_capture_authorized=False,
                    input_authorized=True,
                ).model_dump(),
                "risk_category": RiskCategory.MANDATORY_APPROVAL.value,
                "approval_status": ApprovalStatus.PENDING.value,
                "expiry": (now + timedelta(minutes=5)).isoformat(),
                "correlation_id": corr_id,
                "execution_mode": ExecutionMode.DRY_RUN.value,
                "mandatory_approval_reason": mandatory_reason.value,
            }
            raw_act["action_digest"] = compute_action_digest(raw_act)
            act = ActionRequest.model_validate(raw_act)
            app.state.pending_actions[act.action_id] = act
            app.state.action_to_task[act.action_id] = task_id
            sm.transition(TaskState.WAITING_FOR_APPROVAL)
            summary = f"Approval required ({mandatory_reason.value}) — review in Approvals tab."
            app.state.task_summaries[task_id] = summary
            audit.record(
                "dashboard_task_waiting_approval",
                {"task_id": task_id, "action_id": act.action_id},
            )
            await _broadcast_update(
                task_id,
                sm.state.value,
                summary,
                TaskState.POLICY_VALIDATION.value,
                corr_id,
            )
            return {"task_id": task_id, "state": sm.state.value, "summary": summary}

        # Safe dry-run / built-in multi-task skills / screen-aware LLM path
        sm.transition(TaskState.EXECUTING, policy_approved=True)
        sm.transition(TaskState.OBSERVING)
        sm.transition(TaskState.VERIFYING)

        handled, receipts, skill_summary = await asyncio.to_thread(
            skills_dispatcher.try_dispatch, body.prompt.strip()
        )
        if handled:
            evidence = skill_summary
            sm.transition(TaskState.COMPLETED, verification_evidence=evidence)
            app.state.task_summaries[task_id] = evidence
            audit.record(
                "dashboard_skills_dispatched",
                {
                    "task_id": task_id,
                    "count": len(receipts),
                    "kinds": [r.kind for r in receipts],
                },
            )
            await _broadcast_update(
                task_id, sm.state.value, evidence, TaskState.VERIFYING.value, corr_id
            )
            return {
                "task_id": task_id,
                "state": sm.state.value,
                "summary": evidence,
                "provider_id": "asta-skills",
                "model_id": "built-in",
                "screen_shared": False,
                "active_window": "",
                "receipts": [
                    {"kind": r.kind, "status": r.status, "detail": r.detail}
                    for r in receipts
                ],
            }

        want_screen = app.state.screen_capture_authorized and _needs_screen_context(
            body.prompt
        )
        screen_ctx = await asyncio.to_thread(
            _collect_screen_context,
            include_screenshot=want_screen and not app.state.vision_disabled,
            include_ocr=want_screen,
        )
        win_title = str(screen_ctx["window_title"])
        win_proc = str(screen_ctx["process_name"])
        win_context = f"Active window: '{win_title}' ({win_proc})" if win_title else ""
        screen_shared = bool(screen_ctx["screen_shared"])
        provider_id: str | None = None
        model_id: str | None = None

        # Retrieve relevant past experiences (user-visible & deletable in Memory tab)
        past_exps = [r.content for r in memory.retrieve(query=body.prompt.strip())[:4]]

        if app.state.provider_meta:
            sys_prompt = build_chat_system_prompt(
                screen_shared=screen_shared,
                window_title=win_title,
                process_name=win_proc,
                element_names=screen_ctx["element_names"],
                ocr_text=str(screen_ctx["ocr_text"]),
                past_experiences=past_exps,
            )
            try:
                llm_resp = _route_with_vision_fallback(
                    prompt=body.prompt.strip(),
                    system_context=sys_prompt,
                    image_base64=str(screen_ctx["image_base64"]),
                )
                evidence = (
                    llm_resp.text.strip()
                    or "I didn't get a response back from the model. Try asking again!"
                )
                provider_id = llm_resp.provider_id
                model_id = llm_resp.model_id
            except NoAvailableProviderError as exc:
                evidence = f"I couldn't reach a configured AI provider right now: {exc}"
        elif any(k in lower for k in ("window", "screen", "active")):
            if screen_shared:
                ocr_snip = str(screen_ctx["ocr_text"]).strip()
                evidence = win_context or "Screen sharing is on."
                if ocr_snip:
                    evidence += f" I can read: {ocr_snip[:240]}"
            else:
                evidence = (
                    "Screen sharing is currently turned off for your privacy. "
                    "Click 'Share Screen: ON' in the Overview panel and I'll be able to see your screen!"
                )
        else:
            evidence = (
                f"Got it: '{body.prompt.strip()}' (dry_run mode). "
                "Add a free-tier provider in the Providers tab whenever you want live AI replies."
            )

        sm.transition(TaskState.COMPLETED, verification_evidence=evidence)
        app.state.task_summaries[task_id] = evidence
        app.state.chat_history.append(
            {"role": "user", "content": body.prompt.strip()[:600]}
        )
        app.state.chat_history.append({"role": "assistant", "content": evidence[:600]})
        if len(app.state.chat_history) > 20:
            app.state.chat_history = app.state.chat_history[-20:]
        memory.store(
            scope="session",
            session_id="dashboard-session",
            category="task_summary",
            content=evidence,
        )
        audit.record(
            "dashboard_task_completed",
            {
                "task_id": task_id,
                "screen_shared": screen_shared,
                "provider_id": provider_id or "local",
            },
        )
        await _broadcast_update(
            task_id, sm.state.value, evidence, TaskState.VERIFYING.value, corr_id
        )
        return {
            "task_id": task_id,
            "state": sm.state.value,
            "summary": evidence,
            "provider_id": provider_id,
            "model_id": model_id,
            "screen_shared": screen_shared,
            "active_window": win_title,
        }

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
        now = datetime.now(UTC)
        exp = (
            pending.expiry
            if pending.expiry.tzinfo
            else pending.expiry.replace(tzinfo=UTC)
        )
        if now >= exp:
            app.state.pending_actions.pop(action_id, None)
            raise HTTPException(status_code=410, detail="Pending approval has expired")
        audit.record(
            "dashboard_approval_decision",
            {
                "action_id": action_id,
                "approved": body.approved,
                "approved_by": body.approved_by,
            },
        )
        app.state.pending_actions.pop(action_id, None)
        linked_task_id = app.state.action_to_task.pop(action_id, None)
        if linked_task_id and linked_task_id in app.state.tasks:
            sm = app.state.tasks[linked_task_id]
            if sm.state == TaskState.WAITING_FOR_APPROVAL:
                if body.approved:
                    sm.transition(TaskState.EXECUTING, policy_approved=True)
                    sm.transition(TaskState.OBSERVING)
                    sm.transition(TaskState.VERIFYING)
                    ev = f"Approved by {body.approved_by} (dry_run simulated execution)"
                    sm.transition(TaskState.COMPLETED, verification_evidence=ev)
                    app.state.task_summaries[linked_task_id] = ev
                    await _broadcast_update(
                        linked_task_id, sm.state.value, ev, TaskState.VERIFYING.value
                    )
                else:
                    sm.transition(
                        TaskState.CANCELLED, reason=f"Denied by {body.approved_by}"
                    )
                    app.state.task_summaries[linked_task_id] = (
                        f"Denied by {body.approved_by}"
                    )
                    await _broadcast_update(
                        linked_task_id,
                        sm.state.value,
                        f"Denied by {body.approved_by}",
                        TaskState.WAITING_FOR_APPROVAL.value,
                    )
        return {
            "action_id": action_id,
            "approved": body.approved,
            "action_digest": pending.action_digest,
        }

    @app.get("/api/providers")
    async def list_providers(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        import time as _time

        items = []
        now = _time.monotonic()
        for meta in app.state.provider_meta:
            q = app.state.router.get_quota_state(meta["provider_id"])
            status = "healthy"
            if q is not None:
                if q.auth_failed:
                    status = "auth_failed"
                elif q.cooldown_until > now:
                    status = "cooldown"
                elif q.exhausted:
                    status = "exhausted"
            items.append(
                {
                    **meta,
                    "requests_used": q.requests_used if q else 0,
                    "request_limit": q.request_limit if q else 0,
                    "exhausted": q.exhausted if q else False,
                    "tokens_used": q.tokens_used if q else 0,
                    "last_latency_ms": q.last_latency_ms if q else 0,
                    "status": status,
                    "last_error": q.last_error if q else "",
                }
            )
        return {"providers": items}

    @app.post("/api/providers")
    async def register_provider(
        body: ProviderRegisterBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        if body.kind == "gemini":
            adapter = GeminiAdapter(
                provider_id=body.provider_id,
                model_id=body.model_id,
                api_key=body.api_key,
                is_free_tier=body.is_free_tier,
            )
        elif body.kind == "openai_compatible":
            if not body.base_url.strip():
                raise HTTPException(
                    status_code=400, detail="base_url required for openai_compatible"
                )
            adapter = OpenAICompatibleAdapter(
                provider_id=body.provider_id,
                base_url=body.base_url,
                model_id=body.model_id,
                api_key=body.api_key,
                is_free_tier=body.is_free_tier,
            )
        else:
            raise HTTPException(
                status_code=400, detail="kind must be 'gemini' or 'openai_compatible'"
            )

        app.state.router.register_provider(adapter, request_limit=body.request_limit)
        # Never store or return raw api_key in metadata or audit logs (SEC_015, SEC_016)
        meta = {
            "provider_id": body.provider_id,
            "kind": body.kind,
            "model_id": body.model_id,
            "is_free_tier": body.is_free_tier,
            "authenticated": adapter.authenticated,
        }
        app.state.provider_meta = [
            m for m in app.state.provider_meta if m["provider_id"] != body.provider_id
        ]
        app.state.provider_meta.append(meta)
        app.state.vision_disabled = False
        audit.record("provider_registered", meta)
        return meta

    @app.delete("/api/providers/{provider_id}")
    async def delete_provider(
        provider_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        app.state.router._adapters = [
            a for a in app.state.router._adapters if a.provider_id != provider_id
        ]
        app.state.router._quotas.pop(provider_id, None)
        before = len(app.state.provider_meta)
        app.state.provider_meta = [
            m for m in app.state.provider_meta if m["provider_id"] != provider_id
        ]
        deleted = len(app.state.provider_meta) < before
        if deleted:
            audit.record("provider_removed", {"provider_id": provider_id})
        return {"deleted": deleted}

    @app.post("/api/agent/run")
    async def run_agent(
        body: AgentRunBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        task_id = f"agent-{uuid.uuid4().hex[:8]}"
        corr_id = str(uuid.uuid4())
        sm = TaskStateMachine(task_id, "dashboard-session", corr_id)
        sm.transition(TaskState.RECEIVED)
        sm.transition(TaskState.UNDERSTANDING)
        sm.transition(TaskState.CONTEXT_COLLECTION)
        sm.transition(TaskState.PERCEPTION)
        sm.transition(TaskState.PLANNING)
        sm.transition(TaskState.POLICY_VALIDATION)
        app.state.tasks[task_id] = sm

        # Handle built-in safe multi-task skills immediately (e.g. "open whatsapp", timers, alarms, todos)
        handled, receipts, skill_summary = await asyncio.to_thread(
            skills_dispatcher.try_dispatch, body.goal.strip()
        )
        if handled:
            approval_receipts = [r for r in receipts if r.status == "waiting_approval"]
            if approval_receipts:
                ar = approval_receipts[0]
                now = datetime.now(UTC)
                raw_act: dict[str, Any] = {
                    "action_id": f"act-{uuid.uuid4().hex[:8]}",
                    "session_id": "dashboard-session",
                    "device_id": "dashboard-web",
                    "protocol_version": SUPPORTED_PROTOCOL_VERSION,
                    "action_type": ActionType.TYPE_TEXT.value,
                    "target_application": "WhatsApp Web",
                    "target_window": None,
                    "target_element": f"recipient:{ar.recipient}",
                    "parameters": {"recipient": ar.recipient, "text": ar.message_text},
                    "permission_context": PermissionContext(
                        granted_scopes=["input.write"],
                        screen_capture_authorized=app.state.screen_capture_authorized,
                        input_authorized=True,
                    ).model_dump(),
                    "risk_category": RiskCategory.MANDATORY_APPROVAL.value,
                    "approval_status": ApprovalStatus.PENDING.value,
                    "expiry": (now + timedelta(minutes=5)).isoformat(),
                    "correlation_id": corr_id,
                    "execution_mode": app.state.execution_mode.value,
                    "mandatory_approval_reason": MandatoryApprovalReason.MESSAGE_SENDING.value,
                }
                raw_act["action_digest"] = compute_action_digest(raw_act)
                act = ActionRequest.model_validate(raw_act)
                app.state.pending_actions[act.action_id] = act
                app.state.action_to_task[act.action_id] = task_id
                app.state.voice_ctx.update_from_receipts(
                    receipts, pending_approval_id=act.action_id
                )
                sm.transition(TaskState.WAITING_FOR_APPROVAL)
            else:
                app.state.voice_ctx.update_from_receipts(receipts)
                sm.transition(TaskState.EXECUTING, policy_approved=True)
                sm.transition(TaskState.OBSERVING)
                sm.transition(TaskState.VERIFYING)
                sm.transition(TaskState.COMPLETED, verification_evidence=skill_summary)

            app.state.task_summaries[task_id] = skill_summary
            memory.store(
                scope="session",
                session_id="dashboard-session",
                category="experience",
                content=f"Goal: '{body.goal.strip()[:80]}' -> {skill_summary[:160]}",
            )
            audit.record(
                "agent_skills_dispatched",
                {
                    "task_id": task_id,
                    "count": len(receipts),
                    "kinds": [r.kind for r in receipts],
                },
            )
            await _broadcast_update(
                task_id,
                sm.state.value,
                skill_summary,
                TaskState.POLICY_VALIDATION.value
                if approval_receipts
                else TaskState.VERIFYING.value,
                corr_id,
            )
            return {
                "task_id": task_id,
                "state": sm.state.value,
                "execution_mode": app.state.execution_mode.value,
                "summary": skill_summary,
                "steps": [
                    {
                        "step_index": i + 1,
                        "thought": f"Executed built-in safe skill ({r.kind})",
                        "action_type": r.kind.upper(),
                        "parameters": (
                            {"recipient": r.recipient, "text": r.message_text}
                            if r.kind == "message_approval"
                            else {}
                        ),
                        "status": r.status,
                        "observation": r.detail,
                    }
                    for i, r in enumerate(receipts)
                ],
            }

        if not app.state.provider_meta:
            raise HTTPException(
                status_code=400,
                detail="Configure a free-tier AI provider in the Providers tab before running the autonomous agent.",
            )

        # pyrefly: ignore[missing-import]
        from win_client.emergency_stop import EmergencyStopController

        # pyrefly: ignore[missing-import]
        from win_client.input import SafeInputController

        # pyrefly: ignore[missing-import]
        from win_client.window import get_active_window

        stop = EmergencyStopController()
        input_ctrl = SafeInputController(stop)
        mode_val = (
            "live" if app.state.execution_mode == ExecutionMode.LIVE else "dry_run"
        )

        def _observe() -> dict[str, Any]:
            return _collect_screen_context(
                include_screenshot=body.include_screenshot,
                include_ocr=True,
            )

        last_dims: dict[str, int] = {"sw": 0, "sh": 0, "iw": 0, "ih": 0}
        last_screen_map: list[ScreenMapItem] = []

        def _plan_next(step_idx: int, history: list[AgentStepRecord]):
            obs = _observe()
            last_dims["sw"] = int(obs.get("screen_width", 0))
            last_dims["sh"] = int(obs.get("screen_height", 0))
            last_dims["iw"] = int(obs.get("image_width", 0))
            last_dims["ih"] = int(obs.get("image_height", 0))
            last_screen_map.clear()
            last_screen_map.extend(obs.get("screen_map", []))
            past_exps = [
                r.content for r in memory.retrieve(query=body.goal.strip())[:4]
            ]
            best_rcp = app.state.recipes_store.find_best_recipe(
                app_name=str(obs["process_name"]),
                goal=body.goal.strip(),
            )
            if best_rcp is not None and best_rcp.steps:
                past_exps.insert(
                    0,
                    f"Verified recipe for {best_rcp.app_name}: {' -> '.join(best_rcp.steps)}",
                )
            img_size = (last_dims["iw"], last_dims["ih"]) if last_dims["iw"] > 0 else None
            map_text = str(obs.get("screen_map_text", ""))
            sys_prompt = build_agent_system_prompt(
                str(obs["window_title"]),
                str(obs["process_name"]),
                obs["element_names"],
                ocr_text=str(obs["ocr_text"]),
                past_experiences=past_exps,
                image_size=img_size,
                screen_map_text=map_text,
            )
            hist_text = "; ".join(
                f"step {h.step_index}: {h.action_type} -> {h.status} ({h.observation})"
                for h in history
            )
            prompt = (
                f"Goal: {body.goal}\nStep: {step_idx}\nHistory: {hist_text or 'none'}"
            )
            # When we have a Semantic Screen Map, fast text-only models (Groq ~300 ms)
            # can pick CLICK_ITEM(id=N) directly without waiting on slow vision models.
            if map_text:
                resp = app.state.router.route(
                    ProviderRequest(
                        prompt=prompt,
                        required_capability=ModelCapability.TEXT_PLANNING,
                        context_summary=sys_prompt,
                        history=tuple(app.state.chat_history[-10:]),
                    )
                )
            else:
                resp = _route_with_vision_fallback(
                    prompt=prompt,
                    system_context=sys_prompt,
                    image_base64=str(obs["image_base64"]),
                )
            return parse_model_step(resp.text)

        def _exec_step(step_idx: int, proposed) -> AgentStepRecord:
            act = proposed.action_type
            p = proposed.parameters
            try:
                if act == "CLICK_ITEM":
                    item_id = int(p.get("item_id", 0))
                    match = resolve_screen_map_item(last_screen_map, item_id)
                    if match is None:
                        return AgentStepRecord(
                            step_idx,
                            proposed.thought,
                            act,
                            p,
                            "error",
                            f"Screen map item [{item_id}] not found.",
                        )
                    res = input_ctrl.click_coordinate(
                        match.center_x,
                        match.center_y,
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = f"Clicked [{match.item_id}] '{match.label}' ({match.source}): {res.detail}"
                elif act == "CLICK_ELEMENT":
                    # pyrefly: ignore[missing-import]
                    from win_client.uia_actions import click_element_by_name

                    target_name = str(p.get("element_name") or p.get("name") or "")
                    res = click_element_by_name(
                        target_name,
                        input_ctrl=input_ctrl,
                        emergency_stop=stop,
                        screen_capture_authorized=app.state.screen_capture_authorized,
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = f"Clicked '{target_name}': {res.detail}"
                elif act == "TYPE_INTO_ELEMENT":
                    # pyrefly: ignore[missing-import]
                    from win_client.uia_actions import type_into_element_by_name

                    target_name = str(p.get("element_name") or p.get("name") or "")
                    res = type_into_element_by_name(
                        target_name,
                        str(p.get("text", "")),
                        input_ctrl=input_ctrl,
                        emergency_stop=stop,
                        screen_capture_authorized=app.state.screen_capture_authorized,
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = f"Typed into '{target_name}': {res.detail}"
                elif act == "CLICK_COORDINATE":
                    tx, ty = scale_image_point(
                        float(p.get("x", 0)),
                        float(p.get("y", 0)),
                        image_width=last_dims["iw"],
                        image_height=last_dims["ih"],
                        screen_width=last_dims["sw"],
                        screen_height=last_dims["sh"],
                    )
                    res = input_ctrl.click_coordinate(
                        tx,
                        ty,
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = res.detail
                elif act == "TYPE_TEXT":
                    if "x" in p and "y" in p:
                        import time as _t

                        tx, ty = scale_image_point(
                            float(p["x"]),
                            float(p["y"]),
                            image_width=last_dims["iw"],
                            image_height=last_dims["ih"],
                            screen_width=last_dims["sw"],
                            screen_height=last_dims["sh"],
                        )
                        input_ctrl.click_coordinate(tx, ty, input_authorized=True, execution_mode=mode_val)
                        _t.sleep(0.15)
                    res = input_ctrl.type_text(
                        str(p.get("text", "")),
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = res.detail
                elif act == "PRESS_KEY":
                    res = input_ctrl.press_key(
                        str(p.get("key", "")),
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = res.detail
                elif act == "SCROLL":
                    res = input_ctrl.scroll(
                        int(p.get("delta_y", 0)),
                        input_authorized=True,
                        execution_mode=mode_val,
                    )
                    obs = res.detail
                elif act == "GET_ACTIVE_WINDOW":
                    w = get_active_window()
                    obs = (
                        f"Active window: '{w.title}' ({w.process_name})"
                        if w
                        else "No active window"
                    )
                else:
                    return AgentStepRecord(
                        step_idx,
                        proposed.thought,
                        act,
                        p,
                        "denied",
                        f"Unsupported: {act}",
                    )
                return AgentStepRecord(
                    step_idx, proposed.thought, act, p, "completed", obs
                )
            except Exception as exc:  # noqa: BLE001
                return AgentStepRecord(
                    step_idx, proposed.thought, act, p, "error", str(exc)
                )

        try:
            sm.transition(TaskState.EXECUTING, policy_approved=True)
            steps = await asyncio.to_thread(
                run_bounded_loop,
                max_steps=body.max_steps,
                plan_next=_plan_next,
                execute_step=_exec_step,
                is_stopped=lambda: stop.is_stopped,
            )
            sm.transition(TaskState.OBSERVING)
            sm.transition(TaskState.VERIFYING)
            summary = steps[-1].observation if steps else "No steps executed."
            if mode_val == "dry_run" and any(
                s.status == "completed"
                and s.action_type
                in (
                    "CLICK_COORDINATE",
                    "CLICK_ELEMENT",
                    "TYPE_TEXT",
                    "TYPE_INTO_ELEMENT",
                    "PRESS_KEY",
                    "SCROLL",
                )
                for s in steps
            ):
                summary += " (Simulated in DRY RUN mode — switch to LIVE in the header for real clicks/typing.)"
            sm.transition(TaskState.COMPLETED, verification_evidence=summary)
            # Record structured app recipe for genuine experience-based learning
            act_steps = [
                f"{s.action_type}:{s.parameters.get('element_name') or s.parameters.get('key') or ''}".rstrip(
                    ":"
                )
                for s in steps
                if s.status == "completed"
            ]
            if act_steps:
                app.state.recipes_store.record_success(
                    app_name="desktop",
                    goal_pattern=body.goal.strip()[:80],
                    steps=act_steps,
                )
            elif steps and any(s.status in ("error", "denied") for s in steps):
                app.state.recipes_store.record_failure(
                    app_name="desktop",
                    goal_pattern=body.goal.strip()[:80],
                    error=steps[-1].observation,
                )
        except Exception as exc:  # noqa: BLE001
            summary = f"Agent loop failed: {exc}"
            sm.transition(TaskState.FAILED, reason=summary)
            steps = []

        app.state.task_summaries[task_id] = summary
        memory.store(
            scope="session",
            session_id="dashboard-session",
            category="experience",
            content=f"Agent goal: '{body.goal.strip()[:80]}' -> {summary[:160]}",
        )
        audit.record(
            "agent_run_completed",
            {"task_id": task_id, "step_count": len(steps), "mode": mode_val},
        )
        await _broadcast_update(
            task_id, sm.state.value, summary, TaskState.VERIFYING.value, corr_id
        )
        return {
            "task_id": task_id,
            "state": sm.state.value,
            "execution_mode": mode_val,
            "summary": summary,
            "steps": [
                {
                    "step_index": s.step_index,
                    "thought": s.thought,
                    "action_type": s.action_type,
                    "parameters": s.parameters,
                    "status": s.status,
                    "observation": s.observation,
                }
                for s in steps
            ],
        }

    @app.post("/api/mode")
    async def set_execution_mode(
        body: ExecutionModeBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        if body.execution_mode == ExecutionMode.LIVE.value:
            if not body.confirmed:
                raise HTTPException(
                    status_code=400,
                    detail="Enabling live mode requires explicit confirmed=true.",
                )
            app.state.execution_mode = ExecutionMode.LIVE
        elif body.execution_mode == ExecutionMode.DRY_RUN.value:
            app.state.execution_mode = ExecutionMode.DRY_RUN
        else:
            raise HTTPException(
                status_code=400, detail="execution_mode must be 'dry_run' or 'live'"
            )
        audit.record(
            "execution_mode_changed", {"execution_mode": app.state.execution_mode.value}
        )
        return {"execution_mode": app.state.execution_mode.value}

    @app.post("/api/screen/permission")
    async def set_screen_permission(
        body: ScreenPermissionBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        app.state.screen_capture_authorized = body.authorized
        audit.record(
            "screen_capture_permission",
            {"authorized": app.state.screen_capture_authorized},
        )
        return {"authorized": app.state.screen_capture_authorized}

    @app.get("/api/screen/preview")
    async def get_screen_preview(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        if not app.state.screen_capture_authorized:
            raise HTTPException(
                status_code=403,
                detail="Screen capture is OFF. Authorize screen capture first (SEC_007).",
            )
        try:
            # pyrefly: ignore[missing-import]
            from win_client.accessibility import read_foreground_accessibility_tree

            # pyrefly: ignore[missing-import]
            from win_client.capture import capture_screen

            # pyrefly: ignore[missing-import]
            from win_client.emergency_stop import EmergencyStopController

            # pyrefly: ignore[missing-import]
            from win_client.window import get_active_window

            from ..perception.accessibility_parser import parse_accessibility_tree
            from ..perception.coordinates import get_window_dpi_scale

            stop = EmergencyStopController()
            win = get_active_window()
            frame = capture_screen(screen_capture_authorized=True, emergency_stop=stop)
            img = frame.image
            if img.width > 960:
                new_h = max(1, int(img.height * (960 / img.width)))
                img = img.resize((960, new_h))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")

            uia_root = read_foreground_accessibility_tree(
                screen_capture_authorized=True,
                emergency_stop=stop,
                max_depth=2,
                max_nodes=50,
            )
            elements, _ = parse_accessibility_tree(uia_root)
            redacted_count = sum(1 for e in elements if e.is_password)
            dpi = get_window_dpi_scale(win.hwnd if win else 0)

            return {
                "authorized": True,
                "window_title": win.title if win else "",
                "process_name": win.process_name if win else "",
                "dpi_scale": round(dpi, 2),
                "element_count": len(elements),
                "redacted_password_count": redacted_count,
                "is_black": frame.is_black,
                "capture_backend": frame.backend,
                "image_data_url": f"data:image/jpeg;base64,{b64}",
                "captured_at": datetime.now(UTC).isoformat(),
            }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=503, detail=f"Screen preview unavailable: {exc}"
            ) from exc

    @app.get("/api/windows")
    async def list_windows(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        if not app.state.screen_capture_authorized:
            return {"authorized": False, "windows": []}

        def _enum_visible() -> list[dict[str, Any]]:
            results: list[dict[str, Any]] = []
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                WNDENUMPROC = ctypes.WINFUNCTYPE(
                    ctypes.c_bool, wintypes.HWND, wintypes.LPARAM
                )

                def _cb(hwnd: int, _lparam: int) -> bool:
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length <= 0:
                        return True
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title:
                        results.append({"hwnd": hwnd, "title": title})
                    return len(results) < 40

                user32.EnumWindows(WNDENUMPROC(_cb), 0)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Window enumeration skipped: %s", exc)
            return results

        windows = await asyncio.to_thread(_enum_visible)
        return {"authorized": True, "windows": windows}

    @app.get("/api/skills/timers")
    async def list_timers(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return {"timers": [t.__dict__ for t in app.state.skills_store.list_timers()]}

    @app.post("/api/skills/timers")
    async def create_timer(
        body: TimerCreateBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        rec = app.state.skills_store.create_timer(
            label=body.label, duration_seconds=body.duration_seconds
        )
        audit.record(
            "skill_timer_created",
            {"timer_id": rec.timer_id, "duration_seconds": rec.duration_seconds},
        )
        return rec.__dict__

    @app.delete("/api/skills/timers/{timer_id}")
    async def delete_timer(
        timer_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"deleted": app.state.skills_store.delete_timer(timer_id)}

    @app.get("/api/skills/alarms")
    async def list_alarms(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return {"alarms": [a.__dict__ for a in app.state.skills_store.list_alarms()]}

    @app.post("/api/skills/alarms")
    async def create_alarm(
        body: AlarmCreateBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        rec = app.state.skills_store.create_alarm(
            label=body.label,
            time_hhmm=body.time_hhmm,
            recurrence=body.recurrence,
        )
        audit.record(
            "skill_alarm_created",
            {"alarm_id": rec.alarm_id, "time_hhmm": rec.time_hhmm},
        )
        return rec.__dict__

    @app.patch("/api/skills/alarms/{alarm_id}")
    async def toggle_alarm(
        alarm_id: str,
        body: AlarmToggleBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"updated": app.state.skills_store.toggle_alarm(alarm_id, body.enabled)}

    @app.delete("/api/skills/alarms/{alarm_id}")
    async def delete_alarm(
        alarm_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"deleted": app.state.skills_store.delete_alarm(alarm_id)}

    @app.get("/api/skills/todos")
    async def list_todos(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return {"todos": [t.__dict__ for t in app.state.skills_store.list_todos()]}

    @app.post("/api/skills/todos")
    async def create_todo(
        body: TodoCreateBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        rec = app.state.skills_store.create_todo(
            title=body.title, priority=body.priority
        )
        audit.record("skill_todo_created", {"todo_id": rec.todo_id})
        return rec.__dict__

    @app.patch("/api/skills/todos/{todo_id}")
    async def toggle_todo(
        todo_id: str,
        body: TodoToggleBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {
            "updated": app.state.skills_store.set_todo_completed(
                todo_id, body.completed
            )
        }

    @app.delete("/api/skills/todos/{todo_id}")
    async def delete_todo(
        todo_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"deleted": app.state.skills_store.delete_todo(todo_id)}

    @app.get("/api/skills/supported")
    async def list_supported_skills(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        combined = sorted(
            set(app.state.skills_dispatcher.installed_apps.keys())
            | set(app.state.skills_dispatcher.uwp_apps.keys())
        )
        return {
            "websites": sorted(KNOWN_WEBSITES.keys()),
            "apps": sorted(ALLOWED_APPS.keys()),
            "installed_apps": combined[:100],
        }

    @app.get("/api/browser/status")
    async def browser_status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _require_bearer(authorization)
        return {"playwright_available": is_playwright_available()}

    @app.post("/api/browser/navigate")
    async def browser_navigate(
        body: BrowserNavigateBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        try:
            url = await asyncio.to_thread(app.state.browser_agent.navigate, body.url)
            items = await asyncio.to_thread(app.state.browser_agent.extract_dom_items)
            return {"url": url, "items": [it.__dict__ for it in items], "dom_text": format_dom_items(items)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Browser automation unavailable: {exc}") from exc

    @app.post("/api/browser/click")
    async def browser_click(
        body: BrowserActionBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        try:
            res = await asyncio.to_thread(app.state.browser_agent.click_selector, body.selector)
            return {"status": "completed", "detail": res}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/api/browser/type")
    async def browser_type(
        body: BrowserActionBody,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        try:
            res = await asyncio.to_thread(
                app.state.browser_agent.type_selector,
                body.selector,
                body.text,
                submit=body.submit,
            )
            return {"status": "completed", "detail": res}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/voice/context")
    async def get_voice_context(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return app.state.voice_ctx.to_dict()

    @app.get("/api/skills/recipes")
    async def list_recipes(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _require_bearer(authorization)
        return {"recipes": [r.__dict__ for r in app.state.recipes_store.list_recipes()]}

    @app.delete("/api/skills/recipes/{recipe_id}")
    async def delete_recipe(
        recipe_id: str,
        authorization: str | None = Header(default=None),
    ) -> dict[str, bool]:
        _require_bearer(authorization)
        return {"deleted": app.state.recipes_store.delete_recipe(recipe_id)}

    @app.get("/api/memory")
    async def list_memory(
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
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
        app.state.voice_ctx.clear()
        app.state.screen_capture_authorized = False
        app.state.execution_mode = ExecutionMode.DRY_RUN
        audit.record(
            "dashboard_emergency_stop",
            {
                "interrupted_tasks": interrupted,
                "cancelled_approvals": cancelled_approvals,
            },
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
                            raw.get("device_id", "unknown")
                            if isinstance(raw, dict)
                            else "unknown",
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
                        audit.record(
                            "auth_failed", {"device_id": env.device_id, "token": token}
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

                    session_id = str(uuid.uuid4())
                    try:
                        platform_str = env.payload.get(
                            "platform", PlatformType.TEST_FAKE.value
                        )
                        platform_val = PlatformType(platform_str)
                        supported = [
                            ActionType(a)
                            for a in env.payload.get(
                                "supported_actions",
                                [
                                    ActionType.INSPECT_SCREEN.value,
                                    ActionType.GET_ACTIVE_WINDOW.value,
                                ],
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
                    audit.record(
                        "auth_success",
                        {"session_id": session_id, "device_id": env.device_id},
                    )
                    app.state.ws_clients.add(websocket)
                    app.state.devices[session_id] = {
                        "device_id": env.device_id,
                        "platform": platform_val.value,
                        "pairing_state": PairingState.PAIRED.value,
                        "authenticated": True,
                    }
                    await websocket.send_json(
                        _make_envelope(
                            MessageType.AUTH_ACK,
                            session.session_id,
                            session.device_id,
                            env.correlation_id,
                            {
                                "authenticated": True,
                                "execution_mode": session.execution_mode.value,
                            },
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
                                "updated_at": datetime.now(UTC).isoformat(),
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
                        audit.record(
                            "policy_decision", decision.model_dump(mode="json")
                        )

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
                                        "updated_at": datetime.now(UTC).isoformat(),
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
                        audit.record(
                            "approval_verified", decision.model_dump(mode="json")
                        )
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
        finally:
            app.state.ws_clients.discard(websocket)
            if session is not None:
                app.state.devices.pop(session.session_id, None)

    return app
