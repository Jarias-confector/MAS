from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant", "tool"]
TicketOwner = Literal["backend", "frontend", "devops", "coder", "qa"]
TicketStatus = Literal["pending", "in_progress", "done", "failed"]


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens

    def to_dict(self) -> dict[str, int]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class ToolResult:
    tool_call_id: str
    name: str
    content: str
    is_error: bool = False


@dataclass(slots=True)
class Message:
    role: Role
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    raw: Any = None


@dataclass(slots=True)
class LLMResponse:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    raw: Any = None


@dataclass(slots=True)
class AgentResult:
    agent_name: str
    model: str
    output: str
    steps: int
    usage: Usage = field(default_factory=Usage)
    tool_calls_count: int = 0


@dataclass(slots=True)
class Ticket:
    id: str
    title: str
    description: str
    owner: TicketOwner = "coder"
    depends_on: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    status: TicketStatus = "pending"
    result: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Ticket:
        valid_owners = {"backend", "frontend", "devops", "coder", "qa"}
        raw_owner = str(data.get("owner", "coder")).lower()
        owner: TicketOwner = raw_owner if raw_owner in valid_owners else "coder"  # type: ignore[assignment]
        raw_status = str(data.get("status", "pending")).lower()
        status: TicketStatus = raw_status if raw_status in {"pending", "in_progress", "done", "failed"} else "pending"  # type: ignore[assignment]
        return cls(
            id=str(data.get("id", "T1")),
            title=str(data.get("title", "Tarea")),
            description=str(data.get("description", "")),
            owner=owner,
            depends_on=[str(x) for x in (data.get("depends_on") or [])],
            files=[str(x) for x in (data.get("files") or [])],
            status=status,
            result=str(data.get("result", "")),
        )


@dataclass(slots=True)
class RunSummary:
    task: str
    plan: str
    implementation: str
    review: str
    approved: bool
    iterations: int
    tickets: list[Ticket] = field(default_factory=list)
    qa_report: str = ""
    git_branch: str = ""
    git_commit: str = ""
    cancelled: bool = False
    escalated: bool = False
    gate_errors: list[str] = field(default_factory=list)
    usage_by_agent: dict[str, Usage] = field(default_factory=dict)
