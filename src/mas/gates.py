"""Deterministic MAS gates for the Python orchestrator.

The gate logic lives in the standalone skill scripts
(`.agents/skills/mas-harness/scripts/`) so that Claude Code, Antigravity and this
CLI/Web UI all enforce exactly the same rules. This module loads those scripts and
adds the workspace snapshot logic the orchestrator needs to attribute changes to a
specific wave.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

_SCRIPT_DIRS = (
    # Installed wheel: scripts are force-included next to this module.
    Path(__file__).resolve().parent / "_harness_scripts",
    # Source checkout / editable install.
    Path(__file__).resolve().parents[2] / ".agents" / "skills" / "mas-harness" / "scripts",
)

# Generated artefacts that tools (pytest, npm, pip...) create as a side effect.
# They never count as scope violations.
IGNORED_DIRS = {
    ".git",
    ".mas",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "dist",
    "build",
}
IGNORED_SUFFIXES = (".pyc", ".pyo")
_ENV_FILE_RE = re.compile(r"^\.env(\..+)?$")

Snapshot = dict[str, tuple[int, int]]


@lru_cache(maxsize=None)
def _load_script(name: str) -> ModuleType:
    for directory in _SCRIPT_DIRS:
        path = directory / f"{name}.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location(f"mas_gate_{name}", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    searched = ", ".join(str(d) for d in _SCRIPT_DIRS)
    raise FileNotFoundError(f"MAS gate script '{name}.py' not found (searched: {searched})")


def _scope_module() -> ModuleType:
    return _load_script("check_scope")


def _tickets_module() -> ModuleType:
    return _load_script("validate_tickets")


# --------------------------------------------------------------------------- tickets


def extract_ticket_json(pm_output: str) -> Any | None:
    """Return the JSON array emitted by the PM, or None if there is none."""
    match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", pm_output, re.DOTALL | re.IGNORECASE)
    candidates: list[str] = []
    if match:
        candidates.append(match.group(1))
    start, end = pm_output.find("["), pm_output.rfind("]")
    if start != -1 and end > start:
        candidates.append(pm_output[start : end + 1])
    for raw in candidates:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            continue
    return None


def validate_tickets(data: Any) -> tuple[list[str], list[list[str]]]:
    """Same contract as `validate_tickets.py`: (errors, waves of ticket ids)."""
    if data is None:
        return ["PM output does not contain a JSON array of tickets."], []
    return _tickets_module().validate_tickets(data)


# --------------------------------------------------------------------------- workspace


def _is_git_repo(root: Path) -> bool:
    res = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0 and res.stdout.strip() == "true"


def _is_ignored_artifact(rel: str) -> bool:
    parts = rel.split("/")
    return any(p in IGNORED_DIRS for p in parts[:-1]) or rel.endswith(IGNORED_SUFFIXES)


def _list_files(root: Path) -> set[str]:
    files: set[str] = set()
    git_listed = False
    if _is_git_repo(root):
        res = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            git_listed = True
            files.update(p.replace("\\", "/") for p in res.stdout.split("\0") if p)
    if not git_listed:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
            for fname in filenames:
                files.add((Path(dirpath) / fname).relative_to(root).as_posix())
    # .env files are usually git-ignored, but writing them is exactly what we must catch.
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
        for fname in filenames:
            if _ENV_FILE_RE.match(fname):
                files.add((Path(dirpath) / fname).relative_to(root).as_posix())
    return {f for f in files if not _is_ignored_artifact(f)}


def snapshot(root: Path) -> Snapshot:
    """Fingerprint (size, mtime_ns) of every relevant file in the workspace."""
    root = root.resolve()
    snap: Snapshot = {}
    for rel in _list_files(root):
        try:
            st = (root / rel).stat()
        except OSError:
            continue
        snap[rel] = (st.st_size, st.st_mtime_ns)
    return snap


def changed_since(before: Snapshot, after: Snapshot) -> list[str]:
    """Files created, modified or deleted between two snapshots."""
    changed = {f for f, fp in after.items() if before.get(f) != fp}
    changed.update(f for f in before if f not in after)
    return sorted(changed)


def check_changes(
    root: Path,
    changed: list[str],
    *,
    allowed: set[str] | None = None,
    check_secrets: bool = True,
) -> list[str]:
    """Same rules as `check_scope.py`: forbidden paths, ownership scope and secrets."""
    scope = _scope_module()
    errors: list[str] = []
    for f in changed:
        if scope.is_forbidden(f):
            errors.append(f"Forbidden file modified/untracked: {f}")
    if allowed is not None:
        norm_allowed = {scope.norm_path(a) for a in allowed}
        for f in changed:
            if scope.norm_path(f) not in norm_allowed and not scope.is_forbidden(f):
                errors.append(f"Out-of-scope file changed: {f}")
    if check_secrets:
        errors.extend(scope.scan_secrets(root.resolve(), changed))
    return errors


def preflight(root: Path, *, require_mas_branch: bool = False) -> list[str]:
    """Same rules as `check_preflight.py` (git part): protected paths ignored, mas/* branch."""
    root = root.resolve()
    if not _is_git_repo(root):
        return []
    errors: list[str] = []
    if require_mas_branch:
        # symbolic-ref also works on an unborn branch (fresh repo without commits).
        branch = subprocess.run(
            ["git", "symbolic-ref", "--short", "-q", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if not branch.startswith("mas/"):
            errors.append(f"Current branch is '{branch}'; expected 'mas/<slug>'.")
    for protected in (".mas/", ".env"):
        chk = subprocess.run(["git", "check-ignore", "-q", protected], cwd=root, check=False)
        if chk.returncode != 0:
            errors.append(f"'{protected}' is NOT ignored by .gitignore (add it before running MAS).")
    return errors
