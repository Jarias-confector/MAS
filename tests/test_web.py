import threading
import time
from pathlib import Path
from typing import Any

from mas.config import Settings
from mas.llm.base import LLMProvider
from mas.types import LLMResponse, Message, ToolCall, Usage
from mas.web import HarnessSession, create_app
from mas.web.server import ApproveRequest, ConfigRequest, DecisionRequest, RunRequest


class FakeRoleProvider(LLMProvider):
    def __init__(self, name: str, model: str, by_role: dict[str, list[LLMResponse]]) -> None:
        self.name = name
        self.model = model
        self._by_role = {k: list(v) for k, v in by_role.items()}
        self._lock = threading.Lock()

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        low = system.lower()
        role = next((r for r in ("pm", "architect", "qa", "reviewer", "coder") if f"eres {r}" in low), "coder")
        with self._lock:
            return self._by_role[role].pop(0)


def _route_fn(app, path: str, method: str):
    for route in app.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"Route {method} {path} not found")


def test_web_ui_endpoints_and_hitl_flow(tmp_path: Path) -> None:
    settings = Settings(
        anthropic_api_key="test",
        gemini_api_key="test",
        claude_model="claude-test",
        gemini_model="gemini-test",
        workspace=tmp_path,
        claude_roles={"coder"},
        enable_git=False,
        auto_approve=False,
    )

    fake_gemini = FakeRoleProvider(
        "gemini",
        "gemini-test",
        {
            "pm": [
                LLMResponse(
                    text='```json\n[{"id":"T1","title":"Hello","owner":"coder","depends_on":[],"files":["hello.py"],"description":"Crear hello.py"}]\n```',
                    usage=Usage(10, 15),
                )
            ],
            "architect": [LLMResponse(text="Plan: crear hello.py", usage=Usage(10, 10))],
            "qa": [LLMResponse(text="Smoke OK", usage=Usage(5, 5))],
            "reviewer": [LLMResponse(text="OK\nSTATUS: APPROVED", usage=Usage(10, 5))],
        },
    )
    fake_claude = FakeRoleProvider(
        "claude",
        "claude-test",
        {
            "coder": [
                LLMResponse(
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="c1",
                            name="write_file",
                            arguments={"path": "hello.py", "content": "print('hello web')\n"},
                        )
                    ],
                    usage=Usage(15, 20),
                ),
                LLMResponse(text="Creado hello.py", usage=Usage(10, 5)),
            ],
        },
    )

    session = HarnessSession(settings=settings, claude_provider=fake_claude, gemini_provider=fake_gemini)
    app = create_app(session)

    # Dashboard HTML
    html_resp = _route_fn(app, "/", "GET")()
    assert html_resp.status_code == 200
    assert "MAS AI HARNESS" in html_resp.body.decode("utf-8")

    # State, decisions, config toggle (Solo Gemini)
    get_state = _route_fn(app, "/api/state", "GET")
    st = get_state()
    assert st["status"] == "idle"
    assert len(st["team"]) == 8

    dec = _route_fn(app, "/api/decisions", "POST")(DecisionRequest(text="Sin dependencias extra"))
    assert dec["decisions"][0]["text"] == "Sin dependencias extra"

    cfg_off = _route_fn(app, "/api/config", "POST")(ConfigRequest(claude_roles="none"))
    assert cfg_off["claude_roles"] == []
    cfg_on = _route_fn(app, "/api/config", "POST")(ConfigRequest(claude_roles="coder"))
    assert cfg_on["claude_roles"] == ["coder"]

    # Trigger pipeline (pauses at HITL gate)
    _route_fn(app, "/api/run", "POST")(RunRequest(task="Crea hello.py"))

    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = get_state()
        if st["status"] == "awaiting_approval":
            break
        time.sleep(0.05)

    assert st["status"] == "awaiting_approval"
    assert st["pending_approval"]["plan"] == "Plan: crear hello.py"

    # Approve via API
    _route_fn(app, "/api/approve", "POST")(ApproveRequest(action="approve"))

    deadline = time.time() + 5.0
    while time.time() < deadline:
        st = get_state()
        if st["status"] == "idle" and st["last_summary"] is not None:
            break
        time.sleep(0.05)

    assert st["status"] == "idle"
    assert st["last_summary"]["approved"] is True
    assert "hello.py" in st["files"]

    # Read workspace file endpoint
    file_res = _route_fn(app, "/api/file", "GET")(path="hello.py")
    assert "hello web" in file_res["content"]
