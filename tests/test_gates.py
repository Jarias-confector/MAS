import json
import subprocess
from pathlib import Path

from mas import gates
from mas.config import Settings
from mas.orchestrator import Orchestrator
from mas.types import LLMResponse, ToolCall
from test_orchestrator import QueuedProvider

# Built at runtime so the secret scanner never flags this test file itself.
FAKE_KEY = "sk-" + "A1b2C3d4" * 4


def _ticket(tid: str, files: list[str], depends_on: list[str] | None = None, owner: str = "coder") -> dict:
    return {
        "id": tid,
        "title": tid,
        "owner": owner,
        "depends_on": depends_on or [],
        "files": files,
        "description": f"do {tid}",
    }


def _pm(tickets: list[dict]) -> LLMResponse:
    return LLMResponse(text="```json\n" + json.dumps(tickets) + "\n```")


def _write(tid: str, path: str, content: str) -> LLMResponse:
    return LLMResponse(text="", tool_calls=[ToolCall(id=tid, name="write_file", arguments={"path": path, "content": content})])


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        anthropic_api_key="test",
        gemini_api_key="test",
        claude_model="claude-test",
        gemini_model="gemini-test",
        workspace=tmp_path,
        claude_roles={"backend", "frontend", "devops", "qa", "coder"},
        max_review_loops=2,
        max_agent_steps=10,
        max_parallel=2,
        enable_git=True,
        auto_approve=True,
    )
    base.update(overrides)
    return Settings(**base)


# --------------------------------------------------------------------------- ticket gate


def test_validate_tickets_rejects_overlap_cycles_and_forbidden_paths() -> None:
    errors, waves = gates.validate_tickets([_ticket("T1", ["a.py"]), _ticket("T2", ["b.py"], ["T1"])])
    assert errors == []
    assert waves == [["T1"], ["T2"]]

    errors, _ = gates.validate_tickets([_ticket("T1", ["a.py"]), _ticket("T2", ["a.py"])])
    assert any("overlap on 'a.py'" in e for e in errors)

    errors, _ = gates.validate_tickets([_ticket("A", ["a.py"], ["B"]), _ticket("B", ["b.py"], ["A"])])
    assert any("cycle" in e for e in errors)

    errors, _ = gates.validate_tickets([_ticket("T1", [".env"])])
    assert any("forbidden" in e for e in errors)

    errors, _ = gates.validate_tickets(gates.extract_ticket_json("no hay json aquí"))
    assert errors and "JSON" in errors[0]


def test_extract_ticket_json_prefers_fenced_block() -> None:
    text = 'Nota [no json]\n```json\n[{"id": "T1"}]\n```'
    assert gates.extract_ticket_json(text) == [{"id": "T1"}]


# --------------------------------------------------------------------------- scope gate


def test_snapshot_detects_scope_env_and_secret_violations(tmp_path: Path) -> None:
    (tmp_path / "keep.py").write_text("x = 1\n", encoding="utf-8")
    before = gates.snapshot(tmp_path)

    (tmp_path / "owned.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "rogue.py").write_text(f'KEY = "{FAKE_KEY}"\n', encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "owned.cpython-313.pyc").write_bytes(b"\0")

    changed = gates.changed_since(before, gates.snapshot(tmp_path))
    assert changed == [".env", "owned.py", "rogue.py"]

    errors = gates.check_changes(tmp_path, changed, allowed={"owned.py"})
    assert "Forbidden file modified/untracked: .env" in errors
    assert "Out-of-scope file changed: rogue.py" in errors
    assert any(e.startswith("rogue.py:1: potential") for e in errors)
    assert not any("owned.py" in e for e in errors)


def test_preflight_requires_protected_paths_ignored(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    errors = gates.preflight(tmp_path)
    assert any(".env" in e for e in errors) and any(".mas/" in e for e in errors)

    (tmp_path / ".gitignore").write_text(".env\n.mas/\n", encoding="utf-8")
    assert gates.preflight(tmp_path) == []
    assert any("mas/<slug>" in e for e in gates.preflight(tmp_path, require_mas_branch=True))


# --------------------------------------------------------------------------- safety hook


def test_safety_hook_claude_code_payloads() -> None:
    hook = gates._load_script("safety_hook")

    def decision(tool: str, tool_input: dict) -> str | None:
        out = hook.evaluate_claude({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input})
        return None if out is None else out["hookSpecificOutput"]["permissionDecision"]

    assert decision("Bash", {"command": "git push --force origin main"}) == "deny"
    assert decision("Bash", {"command": "git reset --hard HEAD~1"}) == "deny"
    assert decision("PowerShell", {"command": "Remove-Item -Recurse -Force .git"}) == "deny"
    assert decision("Bash", {"command": "echo TOKEN=1 >> .env"}) == "deny"
    assert decision("Bash", {"command": "git push origin mas/x"}) == "ask"
    assert decision("Bash", {"command": "uv run pytest -q"}) is None
    assert decision("Bash", {"command": "cat .env.example > docs/env.md"}) is None
    assert decision("Edit", {"file_path": "C:/repo/.env"}) == "deny"
    assert decision("Write", {"file_path": "/repo/app/.env.local"}) == "deny"
    assert decision("Write", {"file_path": "/repo/.env.example"}) is None
    assert decision("Read", {"file_path": "/repo/.env"}) is None

    # Antigravity contract is unchanged.
    assert hook.evaluate({"toolCall": {"name": "run_command", "args": {"CommandLine": "git push"}}})["decision"] == "force_ask"
    assert hook.evaluate({"toolCall": {"name": "write_file", "args": {"Path": ".env"}}})["decision"] == "deny"


def test_installer_merges_claude_settings(tmp_path: Path) -> None:
    installer = gates._load_script("install_mas")
    target = tmp_path / "proj"
    (target / ".claude").mkdir(parents=True)
    settings_file = target / ".claude" / "settings.json"
    settings_file.write_text(json.dumps({"model": "opus", "hooks": {"PreToolUse": []}}), encoding="utf-8")

    installer.install(target, {"claude"}, force=False)
    installer.install(target, {"claude"}, force=False)  # idempotent

    merged = json.loads(settings_file.read_text(encoding="utf-8"))
    assert merged["model"] == "opus"
    assert len(merged["hooks"]["PreToolUse"]) == 1
    assert "safety_hook.py" in json.dumps(merged)


# --------------------------------------------------------------------------- orchestrator wiring


def test_pipeline_retries_pm_until_tickets_pass_gate(tmp_path: Path) -> None:
    bad = [_ticket("T1", ["a.py"]), _ticket("T2", ["a.py"])]  # overlap in same wave
    good = [_ticket("T1", ["a.py"])]
    fake = QueuedProvider(
        "claude",
        "claude-test",
        {
            "pm": [_pm(bad), _pm(good)],
            "architect": [LLMResponse(text="Plan")],
            "coder": [_write("c1", "a.py", "A = 1\n"), LLMResponse(text="ok")],
            "qa": [LLMResponse(text="QA ok")],
            "reviewer": [LLMResponse(text="STATUS: APPROVED")],
        },
    )
    settings = _settings(tmp_path, claude_roles={"pm", "architect", "coder", "qa", "reviewer"})
    summary = Orchestrator(settings=settings, claude_provider=fake, gemini_provider=None).run_pipeline("Tarea A")

    assert fake.invoked_roles.count("pm") == 2
    assert summary.approved is True and summary.escalated is False
    assert len(summary.git_commit) >= 7


def test_pipeline_escalates_when_pm_never_passes_gate(tmp_path: Path) -> None:
    bad = _pm([_ticket("T1", [".env"])])
    fake = QueuedProvider("claude", "claude-test", {"pm": [bad, bad, bad]})
    settings = _settings(tmp_path, claude_roles={"pm", "architect", "coder", "qa", "reviewer"})
    summary = Orchestrator(settings=settings, claude_provider=fake, gemini_provider=None).run_pipeline("Tarea")

    assert summary.escalated is True and summary.approved is False
    assert fake.invoked_roles == ["pm", "pm", "pm"]
    assert any("forbidden" in e for e in summary.gate_errors)
    assert not (tmp_path / ".git").exists()


def test_pipeline_stops_when_wave_touches_unowned_file(tmp_path: Path) -> None:
    fake = QueuedProvider(
        "claude",
        "claude-test",
        {
            "pm": [_pm([_ticket("T1", ["api.py"], owner="backend"), _ticket("T2", ["ui.html"], ["T1"], owner="frontend")])],
            "architect": [LLMResponse(text="Plan")],
            "backend": [_write("b1", "api.py", "x = 1\n"), _write("b2", "ui.html", "<p>robado</p>\n"), LLMResponse(text="ok")],
        },
    )
    settings = _settings(tmp_path, claude_roles={"pm", "architect", "backend", "frontend", "coder", "qa", "reviewer"})
    summary = Orchestrator(settings=settings, claude_provider=fake, gemini_provider=None).run_pipeline("Tarea")

    assert summary.escalated is True
    assert summary.git_commit == ""
    assert any("Out-of-scope file changed: ui.html" in e for e in summary.gate_errors)
    assert "frontend" not in fake.invoked_roles and "qa" not in fake.invoked_roles


def test_final_gate_blocks_secret_and_sends_it_to_coder(tmp_path: Path) -> None:
    fake = QueuedProvider(
        "claude",
        "claude-test",
        {
            "pm": [_pm([_ticket("T1", ["cfg.py"])])],
            "architect": [LLMResponse(text="Plan")],
            "coder": [
                _write("c1", "cfg.py", f'KEY = "{FAKE_KEY}"\n'),
                LLMResponse(text="hecho"),
            ],
            "qa": [LLMResponse(text="QA ok")],
            "reviewer": [LLMResponse(text="STATUS: APPROVED"), LLMResponse(text="STATUS: APPROVED")],
        },
    )
    settings = _settings(tmp_path, claude_roles={"pm", "architect", "coder", "qa", "reviewer"})
    orch = Orchestrator(settings=settings, claude_provider=fake, gemini_provider=None)

    # Wave gate already scans secrets: the hardcoded key stops the run before QA.
    summary = orch.run_pipeline("Config")
    assert summary.escalated is True
    assert any("potential OpenAI/Anthropic key" in e for e in summary.gate_errors)
    assert summary.git_commit == ""

    # Secret introduced later (QA phase) is caught by the final gate and handed to the coder.
    tmp2 = tmp_path / "second"
    tmp2.mkdir()
    fake2 = QueuedProvider(
        "claude",
        "claude-test",
        {
            "pm": [_pm([_ticket("T1", ["cfg.py"])])],
            "architect": [LLMResponse(text="Plan")],
            "coder": [
                _write("c1", "cfg.py", 'import os\nKEY = os.environ["KEY"]\n'),
                LLMResponse(text="hecho"),
                _write("c2", "test_cfg.py", "def test_ok():\n    assert True\n"),
                LLMResponse(text="secreto eliminado"),
            ],
            "qa": [_write("q1", "test_cfg.py", f'KEY = "{FAKE_KEY}"\n'), LLMResponse(text="QA ok")],
            "reviewer": [LLMResponse(text="STATUS: APPROVED"), LLMResponse(text="STATUS: APPROVED")],
        },
    )
    orch2 = Orchestrator(settings=_settings(tmp2, claude_roles={"pm", "architect", "coder", "qa", "reviewer"}), claude_provider=fake2, gemini_provider=None)
    summary2 = orch2.run_pipeline("Config 2")
    assert summary2.approved is True
    assert summary2.iterations == 2
    assert "secreto eliminado" in summary2.implementation
    assert len(summary2.git_commit) >= 7
