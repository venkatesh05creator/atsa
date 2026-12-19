"""AI Orchestrator Coordinator (MODULE_01): intent, planning, and verified execution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Optional

from ..automation.executor import ActionExecutor, ExecutionAdapter, ExecutionReport
from ..memory.store import MemoryEngine
from ..protocol.digest import compute_action_digest
from ..protocol.models import (
    ActionApproval,
    ActionRequest,
    ActionType,
    ApprovalStatus,
    ExecutionMode,
    PermissionContext,
    RiskCategory,
    SessionInfo,
    SUPPORTED_PROTOCOL_VERSION,
)
from ..protocol.state_machine import TaskState


class IntentKind(str, Enum):
    INSPECT_AND_ACT = "inspect_and_act"
    RESEARCH_ONLY = "research_only"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class PlannedStep:
    step_id: str
    action: ActionRequest


@dataclass(frozen=True)
class OrchestrationResult:
    task_id: str
    intent: IntentKind
    completed: bool
    step_reports: list[ExecutionReport] = field(default_factory=list)
    summary: str = ""
    failure_reason: Optional[str] = None


class IntentParser:
    """Deterministic baseline intent classifier."""

    def parse(self, user_request: str) -> IntentKind:
        text = user_request.strip().lower()
        if not text:
            return IntentKind.UNSUPPORTED
        if any(kw in text for kw in ("search", "research", "summarize doc")):
            return IntentKind.RESEARCH_ONLY
        return IntentKind.INSPECT_AND_ACT


class TaskPlanner:
    """Builds structured ActionRequests for a user goal (never executes directly)."""

    def build_action(
        self,
        *,
        session: SessionInfo,
        action_type: ActionType,
        target_application: Optional[str] = None,
        target_window: Optional[str] = None,
        target_element: Optional[str] = None,
        parameters: Optional[dict[str, Any]] = None,
        permission_context: Optional[PermissionContext] = None,
        risk_category: RiskCategory = RiskCategory.READ_ONLY,
        correlation_id: Optional[str] = None,
    ) -> ActionRequest:
        corr = correlation_id or f"corr-{uuid.uuid4().hex[:8]}"
        expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
        raw: dict[str, Any] = {
            "action_id": f"act-{uuid.uuid4().hex[:8]}",
            "session_id": session.session_id,
            "device_id": session.device_id,
            "protocol_version": SUPPORTED_PROTOCOL_VERSION,
            "action_type": action_type.value,
            "target_application": target_application,
            "target_window": target_window,
            "target_element": target_element,
            "parameters": parameters or {},
            "permission_context": (
                permission_context.model_dump()
                if permission_context
                else PermissionContext(
                    granted_scopes=["screen.read", "input.write"],
                    screen_capture_authorized=True,
                    input_authorized=True,
                ).model_dump()
            ),
            "risk_category": risk_category.value,
            "approval_status": ApprovalStatus.PENDING.value,
            "expiry": expiry.isoformat(),
            "correlation_id": corr,
            "execution_mode": ExecutionMode.DRY_RUN.value,
            "mandatory_approval_reason": None,
        }
        raw["action_digest"] = compute_action_digest(raw)
        return ActionRequest.model_validate(raw)


class Coordinator:
    """Executes multi-step plans via ActionExecutor and records verified summaries."""

    def __init__(
        self,
        *,
        executor: ActionExecutor,
        memory: MemoryEngine,
        intent_parser: Optional[IntentParser] = None,
    ) -> None:
        self._executor = executor
        self._memory = memory
        self._intent_parser = intent_parser or IntentParser()

    def execute_plan(
        self,
        *,
        task_id: str,
        user_request: str,
        steps: list[PlannedStep],
        session: SessionInfo,
        adapter: ExecutionAdapter,
        verifier: Callable[[ActionRequest, dict[str, Any]], Optional[str]],
        approval_provider: Optional[Callable[[ExecutionReport, ActionRequest], Optional[ActionApproval]]] = None,
    ) -> OrchestrationResult:
        intent = self._intent_parser.parse(user_request)
        if intent == IntentKind.UNSUPPORTED or not steps:
            return OrchestrationResult(
                task_id=task_id,
                intent=intent,
                completed=False,
                failure_reason="Unsupported or empty plan; no actions executed.",
            )

        reports: list[ExecutionReport] = []
        for step in steps:
            step_task_id = f"{task_id}:{step.step_id}"
            report = self._executor.run_action(
                task_id=step_task_id,
                action=step.action,
                session=session,
                adapter=adapter,
                verifier=verifier,
            )
            if report.final_state == TaskState.WAITING_FOR_APPROVAL and approval_provider is not None:
                approval = approval_provider(report, step.action)
                if approval is not None:
                    report = self._executor.run_action(
                        task_id=step_task_id,
                        action=step.action,
                        session=session,
                        adapter=adapter,
                        verifier=verifier,
                        approval=approval,
                    )
            reports.append(report)
            if report.final_state != TaskState.COMPLETED:
                return OrchestrationResult(
                    task_id=task_id,
                    intent=intent,
                    completed=False,
                    step_reports=reports,
                    failure_reason=f"Step {step.step_id} ended in {report.final_state.value}",
                )

        summary = f"Completed {len(reports)} verified step(s) for task {task_id}."
        self._memory.store(
            scope="session",
            session_id=session.session_id,
            category="task_summary",
            content=summary,
        )
        return OrchestrationResult(
            task_id=task_id,
            intent=intent,
            completed=True,
            step_reports=reports,
            summary=summary,
        )
