"""Unit & policy tests for Phase 11 Advanced Intelligence."""

import pytest

from brain.automation.approval import ApprovalManager
from brain.automation.executor import ActionExecutor
from brain.memory.store import MemoryEngine
from brain.orchestrator.coordinator import PlannedStep, TaskPlanner
from brain.orchestrator.roles import AdvancedCoordinator, McpToolBridge
from brain.policy.audit import AuditLogger
from brain.policy.engine import PolicyEngine
from brain.protocol.models import ActionRequest, ActionType, PermissionContext, RiskCategory
from model_router.contracts import ModelCapability, ModelDescriptor, ProviderRequest, ProviderResponse
from model_router.router import ModelRouter
from research.registry import ToolRegistry, ToolScope
from tests.fixtures.protocol_fixtures import make_session


class _FreeProvider:
    provider_id = "free-local"
    authenticated = True
    models = [
        ModelDescriptor(
            model_id="local-planner-v1",
            capabilities=frozenset({ModelCapability.TEXT_PLANNING}),
            is_free_tier=True,
        )
    ]

    def generate(self, request: ProviderRequest, model: ModelDescriptor) -> ProviderResponse:
        return ProviderResponse(
            provider_id=self.provider_id,
            model_id=model.model_id,
            text="planned",
        )


class _DryAdapter:
    def execute_action(self, action: ActionRequest) -> dict:
        return {"executed": False}


def test_advanced_workflow_uses_memory_mcp_policy_and_measures_metrics() -> None:
    mem = MemoryEngine(":memory:")
    try:
        mem.store(
            scope="long_term",
            session_id="sess-001",
            category="preference",
            content="Always verify window title after click",
            approved_by_user=True,
        )
        registry = ToolRegistry()
        bridge = McpToolBridge(registry)
        qname = bridge.register_mcp_tool(
            server_name="docs",
            tool_name="lookup",
            scope=ToolScope.READ_ONLY,
            description="Read-only doc lookup",
            handler=lambda args: {"found": True, "topic": args.get("topic")},
        )

        router = ModelRouter()
        router.register_provider(_FreeProvider())

        adv = AdvancedCoordinator(
            executor=ActionExecutor(
                policy=PolicyEngine(),
                audit=AuditLogger(),
                approvals=ApprovalManager(),
            ),
            memory=mem,
            router=router,
            tools=registry,
        )
        session = make_session()
        planner = TaskPlanner()
        step = PlannedStep(
            step_id="adv-1",
            action=planner.build_action(
                session=session,
                action_type=ActionType.GET_ACTIVE_WINDOW,
                permission_context=PermissionContext(
                    granted_scopes=["screen.read"],
                    screen_capture_authorized=True,
                    input_authorized=False,
                ),
                risk_category=RiskCategory.READ_ONLY,
            ),
        )

        # Unauthorized MCP scope must fail closed
        with pytest.raises(PermissionError):
            adv.run_contextual_workflow(
                task_id="t-adv-denied",
                user_request="Inspect window with docs lookup",
                steps=[step],
                session=session,
                adapter=_DryAdapter(),
                verifier=lambda a, r: "Verified",
                granted_tool_scopes=[],
                mcp_tool_calls=[(qname, {"topic": "window"})],
            )

        # Authorized MCP scope succeeds and measures performance/cost
        res = adv.run_contextual_workflow(
            task_id="t-adv-ok",
            user_request="Inspect window with docs lookup",
            steps=[step],
            session=session,
            adapter=_DryAdapter(),
            verifier=lambda a, r: "Verified",
            granted_tool_scopes=[ToolScope.READ_ONLY.value],
            mcp_tool_calls=[(qname, {"topic": "window"})],
        )
        assert res.orchestration.completed is True
        assert res.injected_memory_count >= 1
        assert res.metrics.model_invocations == 1
        assert res.metrics.duration_ms >= 0.0
        assert res.metrics.estimated_cost_inr is None
    finally:
        mem.close()
