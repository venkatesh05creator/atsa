"""Phase 11: Specialized agent roles, MCP tool bridge, and cost/performance metrics."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from model_router.contracts import ModelCapability, ProviderRequest
from model_router.router import ModelRouter
from research.registry import RegisteredTool, ToolRegistry, ToolScope

from ..automation.executor import ActionExecutor
from ..memory.store import MemoryEngine
from ..protocol.models import ActionApproval, ActionRequest, SessionInfo
from .coordinator import Coordinator, OrchestrationResult, PlannedStep


@dataclass(frozen=True)
class WorkflowMetrics:
    duration_ms: float
    model_invocations: int
    steps_executed: int
    estimated_cost_inr: Optional[float] = None


@dataclass(frozen=True)
class AdvancedWorkflowResult:
    orchestration: OrchestrationResult
    metrics: WorkflowMetrics
    injected_memory_count: int
    research_notes: list[str] = field(default_factory=list)


class McpToolBridge:
    """Bridges MCP-compatible tool definitions into the permission-checked ToolRegistry."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def register_mcp_tool(
        self,
        *,
        server_name: str,
        tool_name: str,
        scope: ToolScope,
        description: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> str:
        qualified_name = f"mcp.{server_name}.{tool_name}"
        self._registry.register(
            RegisteredTool(
                name=qualified_name,
                scope=scope,
                description=description,
                handler=handler,
            )
        )
        return qualified_name


class AdvancedCoordinator:
    """Coordinates specialized roles while enforcing PolicyEngine and measuring cost/latency."""

    def __init__(
        self,
        *,
        executor: ActionExecutor,
        memory: MemoryEngine,
        router: Optional[ModelRouter] = None,
        tools: Optional[ToolRegistry] = None,
    ) -> None:
        self._base = Coordinator(executor=executor, memory=memory)
        self._memory = memory
        self._router = router
        self._tools = tools or ToolRegistry()

    def run_contextual_workflow(
        self,
        *,
        task_id: str,
        user_request: str,
        steps: list[PlannedStep],
        session: SessionInfo,
        adapter: Any,
        verifier: Callable[[ActionRequest, dict[str, Any]], Optional[str]],
        granted_tool_scopes: Optional[list[str]] = None,
        mcp_tool_calls: Optional[list[tuple[str, dict[str, Any]]]] = None,
        approval_provider: Optional[Callable[[Any, ActionRequest], Optional[ActionApproval]]] = None,
    ) -> AdvancedWorkflowResult:
        t0 = time.perf_counter()
        model_calls = 0
        notes: list[str] = []

        # 1. Context-aware memory retrieval
        relevant_mem = self._memory.retrieve(session_id=session.session_id, scope="session")
        relevant_mem.extend(self._memory.retrieve(scope="long_term"))

        # 2. Optional ResearchRole via permission-checked MCP/ToolRegistry
        if mcp_tool_calls:
            scopes = granted_tool_scopes or []
            for tool_name, args in mcp_tool_calls:
                res = self._tools.invoke(tool_name, args, granted_scopes=scopes)
                notes.append(f"{res.tool_name}: {res.output}")

        # 3. Optional PlannerRole consultation via ModelRouter
        if self._router is not None:
            context_summary = "; ".join(m.content for m in relevant_mem[:3])
            self._router.route(
                ProviderRequest(
                    prompt=user_request,
                    required_capability=ModelCapability.TEXT_PLANNING,
                    context_summary=context_summary,
                )
            )
            model_calls += 1

        # 4. Execute through PolicyEngine-enforced Coordinator
        orch = self._base.execute_plan(
            task_id=task_id,
            user_request=user_request,
            steps=steps,
            session=session,
            adapter=adapter,
            verifier=verifier,
            approval_provider=approval_provider,
        )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return AdvancedWorkflowResult(
            orchestration=orch,
            metrics=WorkflowMetrics(
                duration_ms=elapsed_ms,
                model_invocations=model_calls,
                steps_executed=sum(1 for r in orch.step_reports if r.attempts > 0),
                estimated_cost_inr=None,
            ),
            injected_memory_count=len(relevant_mem),
            research_notes=notes,
        )
