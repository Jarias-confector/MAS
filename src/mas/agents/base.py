from __future__ import annotations

from typing import Any, Callable

from mas.llm.base import LLMProvider
from mas.tools.registry import ToolRegistry
from mas.types import AgentResult, Message, ToolResult, Usage

EventCallback = Callable[[str, dict[str, Any]], None]


class Agent:
    def __init__(
        self,
        *,
        name: str,
        system_prompt: str,
        provider: LLMProvider,
        tools: ToolRegistry | None = None,
        max_steps: int = 8,
        max_tokens: int = 2048,
        temperature: float = 0.2,
    ) -> None:
        self.name = name
        self.system_prompt = system_prompt
        self.provider = provider
        self.tools = tools or ToolRegistry()
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.temperature = temperature

    def run(self, prompt: str, on_event: EventCallback | None = None) -> AgentResult:
        messages: list[Message] = [Message(role="user", text=prompt)]
        total_usage = Usage()
        tool_calls_count = 0
        tool_schemas = self.tools.schemas()

        if on_event:
            on_event("agent_start", {"agent": self.name, "provider": self.provider.name, "model": self.provider.model})

        last_text = ""
        for step in range(1, self.max_steps + 1):
            resp = self.provider.generate(
                system=self.system_prompt,
                messages=messages,
                tools=tool_schemas or None,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            total_usage.add(resp.usage)
            last_text = resp.text

            messages.append(
                Message(
                    role="assistant",
                    text=resp.text,
                    tool_calls=resp.tool_calls,
                    raw=resp.raw,
                )
            )

            if not resp.tool_calls:
                if on_event:
                    on_event("agent_done", {"agent": self.name, "steps": step, "usage": total_usage})
                return AgentResult(
                    agent_name=self.name,
                    model=self.provider.model,
                    output=resp.text,
                    steps=step,
                    usage=total_usage,
                    tool_calls_count=tool_calls_count,
                )

            results: list[ToolResult] = []
            for call in resp.tool_calls:
                tool_calls_count += 1
                if on_event:
                    on_event("tool_call", {"agent": self.name, "tool": call.name, "args": call.arguments})
                res = self.tools.execute(call)
                results.append(res)
                if on_event:
                    on_event("tool_result", {"agent": self.name, "tool": call.name, "is_error": res.is_error})

            messages.append(Message(role="tool", tool_results=results))

        if on_event:
            on_event("agent_done", {"agent": self.name, "steps": self.max_steps, "usage": total_usage})
        return AgentResult(
            agent_name=self.name,
            model=self.provider.model,
            output=last_text or "(límite de pasos alcanzado sin respuesta final)",
            steps=self.max_steps,
            usage=total_usage,
            tool_calls_count=tool_calls_count,
        )
