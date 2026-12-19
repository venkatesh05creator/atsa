"""Integration tests for Phase 5 multi-step Coordinator orchestration."""

from brain.automation.approval import ApprovalManager
from brain.automation.executor import ActionExecutor
from brain.memory.store import MemoryEngine
from brain.orchestrator.coordinator import Coordinator, PlannedStep, TaskPlanner
from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.models import ActionRequest, ActionType, PermissionContext, RiskCategory
from brain.protocol.state_machine import TaskState
from tests.fixtures.protocol_fixtures import make_session


class _DryRunAdapter:
    def __init__(self) -> None:
        self.executed_ids: list[str] = []

    def execute_action(self, action: ActionRequest) -> dict:
        self.executed_ids.append(action.action_id)
        return {"executed": False, "action_type": action.action_type.value}


def test_multistep_orchestration_completes_only_with_verified_steps() -> None:
    mem = MemoryEngine(":memory:")
    try:
        executor = ActionExecutor(
            policy=PolicyEngine(),
            audit=AuditLogger(),
            approvals=ApprovalManager(),
        )
        coordinator = Coordinator(executor=executor, memory=mem)
        planner = TaskPlanner()
        session = make_session()
        adapter = _DryRunAdapter()

        perms = PermissionContext(
            granted_scopes=["screen.read", "input.write"],
            screen_capture_authorized=True,
            input_authorized=True,
        )
        step1 = PlannedStep(
            step_id="s1",
            action=planner.build_action(
                session=session,
                action_type=ActionType.GET_ACTIVE_WINDOW,
                permission_context=perms,
                risk_category=RiskCategory.READ_ONLY,
            ),
        )
        step2 = PlannedStep(
            step_id="s2",
            action=planner.build_action(
                session=session,
                action_type=ActionType.CLICK_ELEMENT,
                target_application="Notepad",
                target_element="Save",
                permission_context=perms,
                risk_category=RiskCategory.LOW_IMPACT,
            ),
        )

        result = coordinator.execute_plan(
            task_id="task-multi-1",
            user_request="Inspect active window and click Save",
            steps=[step1, step2],
            session=session,
            adapter=adapter,
            verifier=lambda a, r: f"Verified {a.action_type.value}",
        )
        assert result.completed is True
        assert len(result.step_reports) == 2
        assert all(r.final_state == TaskState.COMPLETED for r in result.step_reports)
        assert len(mem.retrieve(session_id=session.session_id, scope="session")) == 1
    finally:
        mem.close()


def test_multistep_orchestration_does_not_fabricate_success_when_step_fails() -> None:
    mem = MemoryEngine(":memory:")
    try:
        executor = ActionExecutor(
            policy=PolicyEngine(),
            audit=AuditLogger(),
            approvals=ApprovalManager(),
        )
        coordinator = Coordinator(executor=executor, memory=mem)
        planner = TaskPlanner()
        session = make_session()
        adapter = _DryRunAdapter()

        step1 = PlannedStep(
            step_id="s1",
            action=planner.build_action(
                session=session,
                action_type=ActionType.INSPECT_SCREEN,
                permission_context=PermissionContext(
                    granted_scopes=["screen.read"],
                    screen_capture_authorized=True,
                    input_authorized=False,
                ),
                risk_category=RiskCategory.READ_ONLY,
            ),
        )
        result = coordinator.execute_plan(
            task_id="task-fail-1",
            user_request="Inspect screen",
            steps=[step1],
            session=session,
            adapter=adapter,
            verifier=lambda a, r: None,  # No verification evidence
        )
        assert result.completed is False
        assert result.failure_reason is not None
    finally:
        mem.close()
