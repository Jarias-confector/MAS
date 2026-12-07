from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mas.config import Settings, parse_roles
from mas.llm.base import LLMProvider
from mas.orchestrator import Orchestrator
from mas.types import AgentResult, RunSummary, Ticket, Usage


class HarnessSession:
    """Thread-safe controller bridging Orchestrator with the Web UI (SSE + HITL gate)."""

    def __init__(
        self,
        settings: Settings,
        claude_provider: LLMProvider | None = None,
        gemini_provider: LLMProvider | None = None,
    ) -> None:
        self.settings = settings
        self._claude_override = claude_provider
        self._gemini_override = gemini_provider
        self._lock = threading.Lock()
        self.orch = self._build_orchestrator()

        self.status: str = "idle"  # idle | running | awaiting_approval
        self.active_task: str = ""
        self.pending_approval: dict[str, Any] | None = None
        self.last_summary: dict[str, Any] | None = None
        self.events: deque[dict[str, Any]] = deque(maxlen=300)

        self._approval_event = threading.Event()
        self._approval_decision: tuple[bool, str] = (False, "")
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []

    def _build_orchestrator(self) -> Orchestrator:
        return Orchestrator(
            settings=self.settings,
            claude_provider=self._claude_override,
            gemini_provider=self._gemini_override,
        )

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subscribers.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = [(lp, sub) for lp, sub in self._subscribers if sub is not q]

    def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        record = {
            "ts": time.strftime("%H:%M:%S"),
            "type": event_type,
            "payload": self._serialize_payload(payload),
        }
        with self._lock:
            self.events.append(record)
            subs = list(self._subscribers)
        for loop, q in subs:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._safe_put, q, record)

    @staticmethod
    def _safe_put(q: asyncio.Queue[dict[str, Any]], item: dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    @staticmethod
    def _serialize_payload(payload: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for k, v in payload.items():
            if isinstance(v, Usage):
                clean[k] = v.to_dict()
            elif isinstance(v, Ticket):
                clean[k] = v.to_dict()
            else:
                clean[k] = v
        return clean

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            status = self.status
            active_task = self.active_task
            pending = self.pending_approval
            last_summary = self.last_summary
            recent_events = list(self.events)

        files_raw = self.orch.workspace_tools.list_files()
        files = [] if files_raw.startswith("(") or files_raw.startswith("No existe") else files_raw.splitlines()
        project = self.orch.memory.load_project()
        backlog = [t.to_dict() for t in self.orch.memory.load_backlog()]
        team = [
            {"name": name, "provider": ag.provider.name, "model": ag.provider.model}
            for name, ag in self.orch.team.items()
        ]
        return {
            "status": status,
            "active_task": active_task,
            "workspace": str(self.settings.workspace),
            "provider_mode": self.settings.provider_mode,
            "claude_mode": self.settings.claude_mode,
            "gemini_mode": self.settings.gemini_mode,
            "claude_model": self.settings.claude_cli_model or "default" if self.settings.claude_mode == "cli" else self.settings.claude_model,
            "gemini_model": self.settings.gemini_cli_model or "default" if self.settings.gemini_mode == "cli" else self.settings.gemini_model,
            "claude_roles": sorted(self.settings.claude_roles),
            "enable_git": self.settings.enable_git,
            "auto_approve": self.settings.auto_approve,
            "max_parallel": self.settings.max_parallel,
            "team": team,
            "backlog": backlog,
            "decisions": project.get("decisions", []),
            "runs": project.get("runs", []),
            "architecture": project.get("architecture", ""),
            "git": {
                "branch": self.orch.git.current_branch(),
                "diff": self.orch.git.diff_summary(),
            },
            "files": files,
            "pending_approval": pending,
            "last_summary": last_summary,
            "events": recent_events,
        }

    def update_config(
        self,
        *,
        workspace: str | None = None,
        provider_mode: str | None = None,
        claude_model: str | None = None,
        gemini_model: str | None = None,
        claude_roles: str | None = None,
        enable_git: bool | None = None,
        auto_approve: bool | None = None,
        max_parallel: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self.status != "idle":
                raise RuntimeError("No se puede cambiar configuración mientras hay una ejecución activa.")
            if workspace is not None and workspace.strip():
                self.settings.workspace = Path(workspace.strip()).resolve()
            if provider_mode == "claude-only":
                self.settings.claude_mode = "cli"
                self.settings.claude_roles = parse_roles("all")
            elif provider_mode == "hybrid":
                self.settings.claude_mode = "cli"
                self.settings.gemini_mode = "api"
                if not self.settings.needs_gemini:
                    self.settings.claude_roles = parse_roles("backend,coder")
            elif provider_mode in {"cli", "api"}:
                self.settings.claude_mode = provider_mode  # type: ignore[assignment]
                self.settings.gemini_mode = provider_mode  # type: ignore[assignment]
            if claude_model is not None and claude_model.strip():
                self.settings.claude_model = claude_model.strip()
            if gemini_model is not None and gemini_model.strip():
                self.settings.gemini_model = gemini_model.strip()
            if claude_roles is not None:
                self.settings.claude_roles = parse_roles(claude_roles)
            if enable_git is not None:
                self.settings.enable_git = enable_git
            if auto_approve is not None:
                self.settings.auto_approve = auto_approve
            if max_parallel is not None and max_parallel >= 1:
                self.settings.max_parallel = max_parallel
            self.orch = self._build_orchestrator()
        self.emit("state_updated", {"reason": "config"})
        return self.snapshot()

    def add_decision(self, text: str) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("La decisión no puede estar vacía.")
        self.orch.memory.add_decision(cleaned)
        self.emit("state_updated", {"reason": "decision"})
        return self.snapshot()

    def read_workspace_file(self, rel_path: str) -> str:
        return self.orch.workspace_tools.read_file(rel_path, start_line=1, end_line=400)

    def _hitl_gate(self, plan: str, tickets: list[Ticket]) -> tuple[bool, str]:
        self._approval_event.clear()
        payload = {"plan": plan, "tickets": [t.to_dict() for t in tickets]}
        with self._lock:
            self.status = "awaiting_approval"
            self.pending_approval = payload
        self.emit("hitl_required", payload)
        self._approval_event.wait()
        with self._lock:
            decision = self._approval_decision
            self.pending_approval = None
            self.status = "running"
        return decision

    def submit_approval(self, action: str, feedback: str = "") -> None:
        act = action.lower().strip()
        if act not in {"approve", "revise", "cancel"}:
            raise ValueError("Acción inválida. Usa: approve, revise, cancel.")
        with self._lock:
            if self.status != "awaiting_approval":
                raise RuntimeError("No hay ningún plan esperando aprobación.")
            if act == "approve":
                self._approval_decision = (True, "")
            elif act == "revise":
                self._approval_decision = (False, feedback.strip() or "Revisa y mejora el plan.")
            else:
                self._approval_decision = (False, "")
        self.emit("hitl_resolved", {"action": act, "feedback": feedback.strip()})
        self._approval_event.set()

    def start_run(self, task: str, role: str | None = None) -> None:
        prompt = task.strip()
        if not prompt:
            raise ValueError("El prompt no puede estar vacío.")
        with self._lock:
            if self.status != "idle":
                raise RuntimeError("Ya hay una ejecución en curso.")
            self.status = "running"
            self.active_task = f"@{role} {prompt}" if role else prompt
            self.pending_approval = None

        thread = threading.Thread(
            target=self._run_worker,
            args=(prompt, role),
            daemon=True,
        )
        thread.start()

    def _run_worker(self, prompt: str, role: str | None) -> None:
        try:
            if role and role != "pipeline":
                self.emit("phase", {"phase": "single", "detail": f"Ejecutando @{role}"})
                res: AgentResult = self.orch.run_single(role, prompt, on_event=self.emit)
                summary_dict = {
                    "mode": "single",
                    "agent": res.agent_name,
                    "model": res.model,
                    "output": res.output,
                    "steps": res.steps,
                    "usage": {res.agent_name: res.usage.to_dict()},
                }
                with self._lock:
                    self.last_summary = summary_dict
                self.emit("single_complete", summary_dict)
            else:
                approve_cb = None if self.settings.auto_approve else self._hitl_gate
                summary: RunSummary = self.orch.run_pipeline(
                    prompt,
                    on_event=self.emit,
                    approve_fn=approve_cb,
                )
                summary_dict = {
                    "mode": "pipeline",
                    "task": summary.task,
                    "plan": summary.plan,
                    "implementation": summary.implementation,
                    "qa_report": summary.qa_report,
                    "review": summary.review,
                    "approved": summary.approved,
                    "cancelled": summary.cancelled,
                    "escalated": summary.escalated,
                    "gate_errors": summary.gate_errors,
                    "iterations": summary.iterations,
                    "git_branch": summary.git_branch,
                    "git_commit": summary.git_commit,
                    "tickets": [t.to_dict() for t in summary.tickets],
                    "usage": {k: v.to_dict() for k, v in summary.usage_by_agent.items()},
                }
                with self._lock:
                    self.last_summary = summary_dict
                self.emit("run_complete", summary_dict)
        except Exception as exc:
            self.emit("error", {"message": f"{type(exc).__name__}: {exc}"})
        finally:
            with self._lock:
                self.status = "idle"
                self.active_task = ""
                self.pending_approval = None
            self.emit("state_updated", {"reason": "done"})
