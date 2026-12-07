from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


class GitManager:
    """Minimal git integration for feature branches, diffs, and automated commits."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def is_available() -> bool:
        return shutil.which("git") is not None

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            check=check,
        )

    def ensure_repo(self) -> bool:
        if not self.is_available():
            return False
        if not (self.workspace / ".git").exists():
            self._run("init")
            gitignore = self.workspace / ".gitignore"
            existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
            lines = existing.splitlines()
            needed = (".mas/", ".env", "__pycache__/", ".venv/", "node_modules/")
            missing = [entry for entry in needed if entry not in lines]
            if missing:
                sep = "\n" if existing and not existing.endswith("\n") else ""
                gitignore.write_text(existing + sep + "".join(f"{e}\n" for e in missing), encoding="utf-8")
        # Ensure local identity exists so commits never fail in fresh repos.
        name = self._run("config", "--get", "user.name", check=False).stdout.strip()
        if not name:
            self._run("config", "user.name", "MAS Harness")
        email = self._run("config", "--get", "user.email", check=False).stdout.strip()
        if not email:
            self._run("config", "user.email", "mas@local")
        return True

    def current_branch(self) -> str:
        res = self._run("rev-parse", "--abbrev-ref", "HEAD", check=False)
        if res.returncode == 0:
            return res.stdout.strip()
        return ""

    def create_feature_branch(self, task: str) -> str:
        if not self.ensure_repo():
            return ""
        slug = re.sub(r"[^a-z0-9]+", "-", task.lower()).strip("-")[:32] or "task"
        stamp = datetime.now(timezone.utc).strftime("%m%d-%H%M%S")
        branch = f"mas/{slug}-{stamp}"

        has_commit = self._run("rev-parse", "--verify", "HEAD", check=False).returncode == 0
        if has_commit:
            self._run("checkout", "-b", branch)
        else:
            self._run("checkout", "-B", branch)
        return branch

    def diff_summary(self, max_chars: int = 8000) -> str:
        if not (self.workspace / ".git").exists():
            return ""
        status = self._run("status", "--short", check=False).stdout.strip()
        diff = self._run("diff", "--stat", check=False).stdout.strip()
        parts = []
        if status:
            parts.append(f"git status:\n{status}")
        if diff:
            parts.append(f"git diff --stat:\n{diff}")
        return "\n\n".join(parts)[:max_chars]

    def commit_all(self, message: str) -> str:
        if not self.ensure_repo():
            return ""
        self._run("add", "-A")
        status = self._run("status", "--porcelain", check=False).stdout.strip()
        if not status:
            return ""
        self._run("commit", "-m", message)
        return self._run("rev-parse", "--short", "HEAD", check=False).stdout.strip()
