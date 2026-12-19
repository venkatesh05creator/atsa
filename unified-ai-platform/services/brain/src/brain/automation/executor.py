"""Safe action executor enforcing policy, approval, cancellation, and verification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol

from ..policy.audit import AuditLogger
from ..policy.engine import PolicyEngine
from ..protocol.errors import ErrorCode, ProtocolError
from ..protocol.models import (
    ActionApproval,
    ActionRequest,
    PolicyDecisionType,
    SessionInfo,
)
from ..protocol.state_machine import TaskState, TaskStateMachine
from .approval import ApprovalManager
from .retry import RetryController


class ExecutionAdapter(Protocol):
    def execute_action(self, action: ActionRequest) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ExecutionReport:
    task_id: str
    action_id: str
    final_state: TaskState
    executed: bool
    attempts: int
    verification_evidence: Optional[str]
    adapter_result: dict[str, Any]


class ActionExecutor:
    """Coordinates TaskStateMachine, PolicyEngine, ApprovalManager, and ExecutionAdapter."""

    def __init__(
        self,
        *,
        policy: PolicyEngine,
        audit: AuditLogger,
        approvals: ApprovalManager,
        retry: Optional[RetryController] = None,
    ) -> None:
        self._policy = policy
        self._audit = audit
        self._approvals = approvals
        self._retry = retry or RetryController(max_attempts=2)

    def run_action(
        self,
        *,
        task_id: str,
        action: ActionRequest,
        session: SessionInfo,
        adapter: ExecutionAdapter,
        verifier: Callable[[ActionRequest, dict[str, Any]], Optional[str]],
        approval: Optional[ActionApproval] = None,
        cancelled: bool = False,
    ) -> ExecutionReport:
        sm = TaskStateMachine(task_id, session.session_id, action.correlation_id)
        sm.transition(TaskState.RECEIVED)
        sm.transition(TaskState.UNDERSTANDING)
        sm.transition(TaskState.CONTEXT_COLLECTION)
        sm.transition(TaskState.PERCEPTION)
        sm.transition(TaskState.PLANNING)
        sm.transition(TaskState.POLICY_VALIDATION)

        if cancelled:
            sm.interrupt("Action cancelled before policy evaluation")
            self._audit.record("action_cancelled", {"task_id": task_id, "action_id": action.action_id})
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=False,
                attempts=0,
                verification_evidence=None,
                adapter_result={},
            )

        decision = self._policy.evaluate(action, session, approval=approval)
        self._audit.record("policy_evaluated", decision.model_dump(mode="json"))

        if decision.decision == PolicyDecisionType.DENY:
            sm.transition(TaskState.FAILED, reason=decision.reason)
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=False,
                attempts=0,
                verification_evidence=None,
                adapter_result={"reason": decision.reason},
            )

        if decision.decision == PolicyDecisionType.REQUIRE_APPROVAL:
            sm.transition(TaskState.WAITING_FOR_APPROVAL)
            self._approvals.request_approval(action)
            self._audit.record("approval_requested", {"task_id": task_id, "action_id": action.action_id})
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=False,
                attempts=0,
                verification_evidence=None,
                adapter_result={"required_approval_digest": decision.required_approval_digest},
            )

        # Approved / permitted -> EXECUTING
        sm.transition(TaskState.EXECUTING, policy_approved=True)
        attempts = 0
        last_result: dict[str, Any] = {}

        while True:
            attempts += 1
            try:
                last_result = adapter.execute_action(action)
                break
            except InterruptedError as exc:
                sm.interrupt(str(exc))
                self._audit.record("action_interrupted", {"task_id": task_id, "action_id": action.action_id})
                return ExecutionReport(
                    task_id=task_id,
                    action_id=action.action_id,
                    final_state=sm.state,
                    executed=False,
                    attempts=attempts,
                    verification_evidence=None,
                    adapter_result={"interrupted": str(exc)},
                )
            except Exception as exc:
                if self._retry.can_retry(attempts, exc):
                    self._audit.record(
                        "action_retry",
                        {"task_id": task_id, "action_id": action.action_id, "attempt": attempts},
                    )
                    continue
                sm.transition(TaskState.FAILED, reason=str(exc))
                self._audit.record(
                    "action_failed",
                    {"task_id": task_id, "action_id": action.action_id, "error": str(exc)},
                )
                return ExecutionReport(
                    task_id=task_id,
                    action_id=action.action_id,
                    final_state=sm.state,
                    executed=False,
                    attempts=attempts,
                    verification_evidence=None,
                    adapter_result={"error": str(exc)},
                )

        sm.transition(TaskState.OBSERVING)
        sm.transition(TaskState.VERIFYING)

        try:
            evidence = verifier(action, last_result)
        except InterruptedError as exc:
            sm.interrupt(str(exc))
            self._audit.record(
                "action_interrupted",
                {"task_id": task_id, "action_id": action.action_id, "error": str(exc)},
            )
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=bool(last_result.get("executed", False)),
                attempts=attempts,
                verification_evidence=None,
                adapter_result={**last_result, "interrupted": str(exc)},
            )
        except (TimeoutError, Exception) as exc:
            sm.transition(TaskState.FAILED, reason=f"Verifier error: {exc}")
            self._audit.record(
                "verification_failed",
                {"task_id": task_id, "action_id": action.action_id, "error": str(exc)},
            )
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=bool(last_result.get("executed", False)),
                attempts=attempts,
                verification_evidence=None,
                adapter_result={**last_result, "verifier_error": str(exc)},
            )

        if not evidence or not evidence.strip():
            sm.transition(TaskState.FAILED, reason="Missing post-action verification evidence")
            self._audit.record("verification_failed", {"task_id": task_id, "action_id": action.action_id})
            return ExecutionReport(
                task_id=task_id,
                action_id=action.action_id,
                final_state=sm.state,
                executed=bool(last_result.get("executed", False)),
                attempts=attempts,
                verification_evidence=None,
                adapter_result=last_result,
            )

        sm.transition(TaskState.COMPLETED, verification_evidence=evidence)
        self._audit.record(
            "action_completed",
            {
                "task_id": task_id,
                "action_id": action.action_id,
                "executed": bool(last_result.get("executed", False)),
                "verification_evidence": evidence,
            },
        )
        return ExecutionReport(
            task_id=task_id,
            action_id=action.action_id,
            final_state=sm.state,
            executed=bool(last_result.get("executed", False)),
            attempts=attempts,
            verification_evidence=evidence,
            adapter_result=last_result,
        )
