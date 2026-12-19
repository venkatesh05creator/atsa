"""Integration tests for Phase 4 safe automation with Windows SafeInputController."""

from brain.automation.approval import ApprovalManager
from brain.automation.executor import ActionExecutor
from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.models import ActionRequest
from brain.protocol.state_machine import TaskState
from tests.fixtures.protocol_fixtures import make_raw_action, make_session
from win_client.emergency_stop import EmergencyStopController
from win_client.input import SafeInputController


class _WindowsSafeAdapter:
    def __init__(self, ctrl: SafeInputController) -> None:
        self._ctrl = ctrl

    def execute_action(self, action: ActionRequest) -> dict:
        if action.action_type.value == "CLICK_ELEMENT":
            res = self._ctrl.click_coordinate(
                100,
                200,
                input_authorized=action.permission_context.input_authorized,
                execution_mode=action.execution_mode.value,
            )
            return {"executed": res.executed, "detail": res.detail}
        if action.action_type.value == "TYPE_TEXT":
            res = self._ctrl.type_text(
                str(action.parameters.get("text", "")),
                input_authorized=action.permission_context.input_authorized,
                execution_mode=action.execution_mode.value,
            )
            return {"executed": res.executed, "detail": res.detail}
        return {"executed": False, "detail": "Simulated read-only"}


def test_sensitive_action_requires_approval_then_executes_and_audits() -> None:
    audit = AuditLogger()
    approvals = ApprovalManager()
    executor = ActionExecutor(policy=PolicyEngine(), audit=audit, approvals=approvals)
    stop = EmergencyStopController()
    adapter = _WindowsSafeAdapter(SafeInputController(stop))
    session = make_session()

    action = ActionRequest.model_validate(
        make_raw_action(
            action_type="CLICK_ELEMENT",
            risk_category="HIGH_IMPACT",
            mandatory_approval_reason="EMAIL_SENDING",
        )
    )

    # 1. Without approval -> WAITING_FOR_APPROVAL
    first = executor.run_action(
        task_id="t-safe-1",
        action=action,
        session=session,
        adapter=adapter,
        verifier=lambda a, r: "Dry-run click verified",
    )
    assert first.final_state == TaskState.WAITING_FOR_APPROVAL
    assert approvals.get_pending(action.action_id) is not None

    # 2. User approves -> COMPLETED with audit trail
    approval = approvals.approve(action.action_id, approved_by="venkatesh")
    second = executor.run_action(
        task_id="t-safe-1",
        action=action,
        session=session,
        adapter=adapter,
        verifier=lambda a, r: "Dry-run click verified",
        approval=approval,
    )
    assert second.final_state == TaskState.COMPLETED
    assert second.executed is False
    assert any(e["event_type"] == "action_completed" for e in audit.events)


def test_emergency_stop_interrupts_executor_and_releases_modifiers() -> None:
    audit = AuditLogger()
    executor = ActionExecutor(policy=PolicyEngine(), audit=audit, approvals=ApprovalManager())
    stop = EmergencyStopController()
    released = {"count": 0}
    stop.register_callback(lambda: released.__setitem__("count", released["count"] + 1))

    adapter = _WindowsSafeAdapter(SafeInputController(stop))
    session = make_session()
    action = ActionRequest.model_validate(make_raw_action(action_type="TYPE_TEXT", risk_category="LOW_IMPACT"))

    stop.trigger("User pressed emergency stop")
    report = executor.run_action(
        task_id="t-stop-1",
        action=action,
        session=session,
        adapter=adapter,
        verifier=lambda a, r: "Should not reach verify",
    )
    assert report.final_state == TaskState.INTERRUPTED
    assert released["count"] == 1
    assert any(e["event_type"] == "action_interrupted" for e in audit.events)
