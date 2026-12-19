"""Permission-validated tool registry (MODULE_07, SEC_010)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable


class ToolScope(str, Enum):
    READ_ONLY = "tool.read_only"
    DOCUMENT_PARSE = "tool.document_parse"
    NETWORK_READ = "tool.network_read"


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    scope: ToolScope
    description: str
    handler: Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class ToolResult:
    tool_name: str
    output: dict[str, Any]
    untrusted_input: bool = True


class ToolRegistry:
    """Registers tools and enforces granted_scopes before invocation."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, tool: RegisteredTool) -> None:
        self._tools[tool.name] = tool

    def list_tools(self) -> list[str]:
        return sorted(self._tools.keys())

    def invoke(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        granted_scopes: list[str],
    ) -> ToolResult:
        tool = self._tools.get(tool_name)
        if tool is None:
            raise KeyError(f"Unknown tool: {tool_name}")
        if tool.scope.value not in granted_scopes:
            raise PermissionError(
                f"Tool '{tool_name}' requires scope '{tool.scope.value}'."
            )
        output = tool.handler(args)
        return ToolResult(tool_name=tool_name, output=output, untrusted_input=True)
