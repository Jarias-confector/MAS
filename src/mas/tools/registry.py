from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from mas.types import ToolCall, ToolResult


@dataclass(slots=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]

    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def subset(self, names: list[str]) -> ToolRegistry:
        return ToolRegistry([self._tools[n] for n in names if n in self._tools])

    def schemas(self) -> list[dict[str, Any]]:
        return [t.schema() for t in self._tools.values()]

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(
                tool_call_id=call.id,
                name=call.name,
                content=f"Error: herramienta desconocida '{call.name}'.",
                is_error=True,
            )
        try:
            output = tool.handler(**call.arguments)
            return ToolResult(
                tool_call_id=call.id,
                name=call.name,
                content=str(output),
                is_error=False,
            )
        except Exception as exc:
            return ToolResult(
                tool_call_id=call.id,
                name=call.name,
                content=f"Error ejecutando '{call.name}': {type(exc).__name__}: {exc}",
                is_error=True,
            )
