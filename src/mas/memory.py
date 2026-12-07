from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mas.types import RunSummary, Ticket


class ProjectMemory:
    """Thread-safe persistent harness state in `<workspace>/.mas/`."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.root = self.workspace / ".mas"
        self.runs_dir = self.root / "runs"
        self.project_file = self.root / "project.json"
        self.backlog_file = self.root / "backlog.json"
        self._lock = threading.Lock()

    def _ensure_dirs(self) -> None:
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _load_project_unlocked(self) -> dict[str, Any]:
        if not self.project_file.is_file():
            return {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "decisions": [],
                "architecture": "",
                "runs": [],
            }
        return json.loads(self.project_file.read_text(encoding="utf-8"))

    def load_project(self) -> dict[str, Any]:
        with self._lock:
            return self._load_project_unlocked()

    def save_project(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._ensure_dirs()
            self._atomic_write(self.project_file, json.dumps(data, indent=2, ensure_ascii=False))

    def add_decision(self, decision: str) -> None:
        with self._lock:
            data = self._load_project_unlocked()
            entry = {"timestamp": datetime.now(timezone.utc).isoformat(), "text": decision.strip()}
            data.setdefault("decisions", []).append(entry)
            self._ensure_dirs()
            self._atomic_write(self.project_file, json.dumps(data, indent=2, ensure_ascii=False))

    def load_backlog(self) -> list[Ticket]:
        with self._lock:
            if not self.backlog_file.is_file():
                return []
            raw = json.loads(self.backlog_file.read_text(encoding="utf-8"))
            return [Ticket.from_dict(item) for item in raw]

    def save_backlog(self, tickets: list[Ticket]) -> None:
        with self._lock:
            self._ensure_dirs()
            payload = [t.to_dict() for t in tickets]
            self._atomic_write(self.backlog_file, json.dumps(payload, indent=2, ensure_ascii=False))

    def record_run(self, summary: RunSummary) -> Path:
        with self._lock:
            self._ensure_dirs()
            now = datetime.now(timezone.utc)
            run_id = now.strftime("%Y%m%d_%H%M%S")
            run_path = self.runs_dir / f"{run_id}.json"

            run_payload = {
                "id": run_id,
                "timestamp": now.isoformat(),
                "task": summary.task,
                "approved": summary.approved,
                "cancelled": summary.cancelled,
                "escalated": summary.escalated,
                "gate_errors": summary.gate_errors,
                "iterations": summary.iterations,
                "git_branch": summary.git_branch,
                "git_commit": summary.git_commit,
                "tickets": [t.to_dict() for t in summary.tickets],
                "plan": summary.plan,
                "implementation": summary.implementation,
                "qa_report": summary.qa_report,
                "review": summary.review,
                "usage": {k: v.to_dict() for k, v in summary.usage_by_agent.items()},
            }
            self._atomic_write(run_path, json.dumps(run_payload, indent=2, ensure_ascii=False))

            project = self._load_project_unlocked()
            if summary.plan and not summary.cancelled:
                project["architecture"] = summary.plan[:4000]
            project.setdefault("runs", []).append(
                {
                    "id": run_id,
                    "task": summary.task[:200],
                    "approved": summary.approved,
                    "git_branch": summary.git_branch,
                    "git_commit": summary.git_commit,
                    "tickets_count": len(summary.tickets),
                }
            )
            project["runs"] = project["runs"][-20:]
            self._atomic_write(self.project_file, json.dumps(project, indent=2, ensure_ascii=False))
            return run_path

    def render_context(self) -> str:
        """Compact memory summary injected into agent prompts."""
        project = self.load_project()
        backlog = self.load_backlog()
        sections: list[str] = []

        decisions = project.get("decisions") or []
        if decisions:
            lines = [f"- {d['text']}" for d in decisions[-10:]]
            sections.append("Decisiones previas:\n" + "\n".join(lines))

        arch = (project.get("architecture") or "").strip()
        if arch:
            sections.append(f"Última arquitectura conocida:\n{arch[:1500]}")

        if backlog:
            lines = [f"- [{t.status}] {t.id} ({t.owner}): {t.title}" for t in backlog[-15:]]
            sections.append("Backlog persistido:\n" + "\n".join(lines))

        runs = project.get("runs") or []
        if runs:
            lines = [
                f"- {r['id']}: {r['task']} ({'APPROVED' if r['approved'] else 'PENDING'})"
                for r in runs[-5:]
            ]
            sections.append("Historial reciente:\n" + "\n".join(lines))

        return "\n\n".join(sections) if sections else "(sin memoria previa del proyecto)"
