import threading
from pathlib import Path
from typing import Any

from mas.config import Settings
from mas.llm.base import LLMProvider
from mas.orchestrator import Orchestrator
from mas.types import LLMResponse, Message, Ticket, ToolCall, Usage


class QueuedProvider(LLMProvider):
    """Thread-safe fake provider routing responses by agent role markers or FIFO queue."""

    def __init__(self, name: str, model: str, responses_by_role: dict[str, list[LLMResponse]]) -> None:
        self.name = name
        self.model = model
        self._by_role = {k: list(v) for k, v in responses_by_role.items()}
        self._lock = threading.Lock()
        self.invoked_roles: list[str] = []

    def _detect_role(self, system: str) -> str:
        low = system.lower()
        for role, marker in [
            ("pm", "eres pm"),
            ("architect", "eres architect"),
            ("backend", "eres backend"),
            ("frontend", "eres frontend"),
            ("devops", "eres devops"),
            ("qa", "eres qa"),
            ("reviewer", "eres reviewer"),
            ("coder", "eres coder"),
        ]:
            if marker in low:
                return role
        return "coder"

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 8192,
    ) -> LLMResponse:
        role = self._detect_role(system)
        with self._lock:
            self.invoked_roles.append(role)
            return self._by_role[role].pop(0)


def test_parse_tickets_and_wave_scheduler() -> None:
    pm_text = """\
Backlog:
```json
[
  {"id": "T1", "title": "API", "owner": "backend", "depends_on": [], "files": ["api.py"], "description": "API"},
  {"id": "T2", "title": "UI", "owner": "frontend", "depends_on": [], "files": ["index.html"], "description": "UI"},
  {"id": "T3", "title": "Docker", "owner": "devops", "depends_on": ["T1", "T2"], "files": ["Dockerfile"], "description": "Docker"}
]
```
"""
    tickets = Orchestrator.parse_tickets(pm_text, fallback_task="fallback")
    assert [t.id for t in tickets] == ["T1", "T2", "T3"]

    waves = Orchestrator.schedule_waves(tickets)
    assert len(waves) == 2
    assert [t.id for t in waves[0]] == ["T1", "T2"]
    assert [t.id for t in waves[1]] == ["T3"]

    # Cycle detection does not hang
    cyclic = [
        Ticket(id="A", title="A", description="", depends_on=["B"]),
        Ticket(id="B", title="B", description="", depends_on=["A"]),
    ]
    c_waves = Orchestrator.schedule_waves(cyclic)
    assert len(c_waves) == 1
    assert [t.id for t in c_waves[0]] == ["A", "B"]


def test_full_harness_parallel_hitl_qa_review_git_and_memory(tmp_path: Path) -> None:
    settings = Settings(
        anthropic_api_key="test",
        gemini_api_key="test",
        claude_model="claude-test",
        gemini_model="gemini-test",
        workspace=tmp_path,
        claude_roles={"backend", "frontend", "devops", "qa", "coder"},
        max_review_loops=3,
        max_agent_steps=10,
        max_parallel=2,
        enable_git=True,
        auto_approve=False,
    )

    pm_json = """```json
[
  {"id": "T1", "title": "Backend API", "owner": "backend", "depends_on": [], "files": ["api.py"], "description": "Crear add"},
  {"id": "T2", "title": "Frontend UI", "owner": "frontend", "depends_on": [], "files": ["ui.html"], "description": "Crear UI"},
  {"id": "T3", "title": "Dockerfile", "owner": "devops", "depends_on": ["T1", "T2"], "files": ["Dockerfile"], "description": "Crear Dockerfile"}
]
```"""

    fake_gemini = QueuedProvider(
        "gemini",
        "gemini-test",
        {
            "pm": [
                LLMResponse(text=pm_json, usage=Usage(10, 20)),
                LLMResponse(text=pm_json, usage=Usage(12, 22)),
            ],
            "architect": [
                LLMResponse(text="Plan borrador v1", usage=Usage(15, 25)),
                LLMResponse(text="Plan revisado v2 con contrato JSON", usage=Usage(18, 28)),
            ],
            "reviewer": [
                LLMResponse(text="Bug en api.py: resta en vez de sumar.\nSTATUS: CHANGES_REQUIRED", usage=Usage(20, 15)),
                LLMResponse(text="Todo correcto y tests en verde.\nSTATUS: APPROVED", usage=Usage(20, 12)),
            ],
        },
    )

    fake_claude = QueuedProvider(
        "claude",
        "claude-test",
        {
            "backend": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="b1",
                            name="write_file",
                            arguments={"path": "api.py", "content": "def add(a, b):\n    return a - b\n"},
                        )
                    ],
                    usage=Usage(30, 30),
                ),
                LLMResponse(text="Backend listo (api.py)", usage=Usage(20, 10)),
            ],
            "frontend": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="f1",
                            name="write_file",
                            arguments={"path": "ui.html", "content": "<h1>App</h1>\n"},
                        )
                    ],
                    usage=Usage(25, 25),
                ),
                LLMResponse(text="Frontend listo (ui.html)", usage=Usage(15, 10)),
            ],
            "devops": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="d1",
                            name="write_file",
                            arguments={"path": "Dockerfile", "content": "FROM python:3.13-slim\n"},
                        )
                    ],
                    usage=Usage(15, 15),
                ),
                LLMResponse(text="Dockerfile creado", usage=Usage(10, 5)),
            ],
            "qa": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="q1",
                            name="write_file",
                            arguments={"path": "test_api.py", "content": "from api import add\nassert add(2, 3) == 5\n"},
                        )
                    ],
                    usage=Usage(20, 20),
                ),
                LLMResponse(text="Test test_api.py creado", usage=Usage(10, 10)),
            ],
            "coder": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="c1",
                            name="edit_file",
                            arguments={"path": "api.py", "target_text": "a - b", "replacement": "a + b"},
                        )
                    ],
                    usage=Usage(25, 20),
                ),
                LLMResponse(text="Bug corregido en api.py", usage=Usage(15, 10)),
            ],
        },
    )

    # Human-in-the-loop: first call requests revision, second approves
    hitl_calls = 0

    def approve_cb(plan: str, tickets: list[Ticket]) -> tuple[bool, str]:
        nonlocal hitl_calls
        hitl_calls += 1
        if hitl_calls == 1:
            return False, "Agrega contrato JSON explícito"
        return True, ""

    orch = Orchestrator(settings=settings, claude_provider=fake_claude, gemini_provider=fake_gemini)
    summary = orch.run_pipeline("Crea app fullstack con Docker", approve_fn=approve_cb)

    assert hitl_calls == 2
    assert summary.approved is True
    assert summary.cancelled is False
    assert summary.iterations == 2
    assert len(summary.tickets) == 3
    assert all(t.status == "done" for t in summary.tickets)
    assert (tmp_path / "api.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
    assert (tmp_path / "ui.html").exists()
    assert (tmp_path / "Dockerfile").exists()
    assert (tmp_path / "test_api.py").exists()

    # Git branch & commit created
    assert summary.git_branch.startswith("mas/")
    assert len(summary.git_commit) >= 7

    # Memory persisted in .mas/
    assert (tmp_path / ".mas" / "project.json").is_file()
    assert (tmp_path / ".mas" / "backlog.json").is_file()
    assert "Agrega contrato JSON explícito" in orch.memory.render_context()


def test_hitl_cancel_stops_before_writing(tmp_path: Path) -> None:
    settings = Settings(
        anthropic_api_key="test",
        gemini_api_key="test",
        claude_model="claude-test",
        gemini_model="gemini-test",
        workspace=tmp_path,
        claude_roles={"coder"},
        enable_git=True,
        auto_approve=False,
    )
    fake_gemini = QueuedProvider(
        "gemini",
        "gemini-test",
        {
            "pm": [LLMResponse(text='[{"id":"T1","title":"X","owner":"coder","depends_on":[],"files":["x.py"],"description":"X"}]')],
            "architect": [LLMResponse(text="Plan X")],
        },
    )
    fake_claude = QueuedProvider("claude", "claude-test", {})

    orch = Orchestrator(settings=settings, claude_provider=fake_claude, gemini_provider=fake_gemini)
    summary = orch.run_pipeline("App cancelada", approve_fn=lambda _p, _t: (False, ""))

    assert summary.cancelled is True
    assert summary.approved is False
    assert fake_claude.invoked_roles == []
    assert not (tmp_path / ".git").exists()


def test_claude_only_works_without_gemini_key(tmp_path: Path) -> None:
    from mas.config import parse_roles

    settings = Settings(
        anthropic_api_key="",
        gemini_api_key="",
        claude_model="claude-test",
        gemini_model="gemini-test",
        workspace=tmp_path,
        claude_mode="cli",
        gemini_mode="api",
        claude_roles=parse_roles("all"),
        enable_git=False,
        auto_approve=True,
    )
    assert settings.needs_gemini is False
    assert settings.provider_mode == "claude-only"
    assert "GEMINI_API_KEY" not in settings.validate_keys()

    fake_claude = QueuedProvider(
        "claude-cli",
        "default",
        {
            "pm": [LLMResponse(text='[{"id":"T1","title":"Ping","owner":"coder","depends_on":[],"files":["ping.py"],"description":"Ping"}]')],
            "architect": [LLMResponse(text="Plan simple")],
            "coder": [LLMResponse(text="Implementado")],
            "qa": [LLMResponse(text="Tests OK")],
            "reviewer": [LLMResponse(text="OK\nSTATUS: APPROVED")],
        },
    )
    orch = Orchestrator(settings=settings, claude_provider=fake_claude, gemini_provider=None)
    assert orch.gemini is None
    summary = orch.run_pipeline("Tarea solo Claude")
    assert summary.approved is True
    assert all(a.provider is fake_claude for a in orch.team.values())

