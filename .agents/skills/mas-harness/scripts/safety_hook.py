#!/usr/bin/env python3
"""PreToolUse safety hook for the MAS harness (Claude Code + Antigravity).

Reads the hook JSON payload from stdin and prints a decision to stdout.
Blocks destructive git ops and edits to .env files; forces confirmation on git push.

Supported payload formats (auto-detected):
- Claude Code: {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {...}}
  Output: {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": ...}}
  Nothing is printed when the hook has no objection, so Claude Code's normal
  permission flow still applies (this hook never auto-approves anything).
- Antigravity: {"toolCall": {"name": "run_command", "args": {...}}, "workspacePaths": [...]}
  Output: {"decision": "allow|ask|force_ask|deny", "reason": ...}
"""

from __future__ import annotations

import json
import os
import re
import sys

BLOCKED_CMD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("force push blocked", re.compile(r"\bgit\s+push\b.*(--force|-f\b)", re.IGNORECASE)),
    ("hard reset blocked", re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE)),
    ("git clean -fd blocked", re.compile(r"\bgit\s+clean\s+-[a-z]*f", re.IGNORECASE)),
    ("deleting .git blocked", re.compile(r"\b(rm|rmdir|Remove-Item|del|rd)\b.*\.git\b", re.IGNORECASE)),
    (
        "writing .env via shell blocked",
        re.compile(r">>?\s*['\"]?(?:[^\s'\"|;&]*[\\/])?\.env(?!\.(?:example|sample|template)\b)(?:\.\w+)?['\"]?(?:\s|$|[;&|])", re.IGNORECASE),
    ),
]

ASK_CMD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("MAS policy: confirm before git push", re.compile(r"\bgit\s+push\b", re.IGNORECASE)),
]

ENV_TEMPLATE_NAMES = {".env.example", ".env.sample", ".env.template"}

CLAUDE_SHELL_TOOLS = {"Bash", "PowerShell"}
CLAUDE_WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def is_protected_env_path(path: str) -> bool:
    base = os.path.basename(path.replace("\\", "/")).lower()
    return base == ".env" or (base.startswith(".env.") and base not in ENV_TEMPLATE_NAMES)


def is_in_workspaces(path: str, workspace_paths: list[str]) -> bool:
    if not workspace_paths:
        return False
    target = os.path.normcase(os.path.abspath(path))
    for ws in workspace_paths:
        root = os.path.normcase(os.path.abspath(ws))
        if target == root or target.startswith(root + os.sep):
            return True
    return False


def check_command(cmd: str) -> tuple[str, str] | None:
    """Return (decision, reason) for a shell command, or None if it is not policed."""
    for reason, pattern in BLOCKED_CMD_PATTERNS:
        if pattern.search(cmd):
            return "deny", f"MAS safety gate: {reason}."
    for reason, pattern in ASK_CMD_PATTERNS:
        if pattern.search(cmd):
            return "ask", reason
    return None


def check_write_path(path: str) -> tuple[str, str] | None:
    if path and is_protected_env_path(path):
        return "deny", "MAS safety gate: modifying .env files is forbidden."
    return None


def evaluate_claude(payload: dict) -> dict | None:
    """Claude Code PreToolUse. Returns hook output JSON, or None for 'no objection'."""
    name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    verdict: tuple[str, str] | None = None
    if name in CLAUDE_SHELL_TOOLS:
        verdict = check_command(str(tool_input.get("command") or ""))
    elif name in CLAUDE_WRITE_TOOLS:
        verdict = check_write_path(str(tool_input.get("file_path") or tool_input.get("notebook_path") or ""))
    if verdict is None:
        return None
    decision, reason = verdict
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }


def evaluate(payload: dict) -> dict:
    """Antigravity PreToolUse."""
    tool_call = payload.get("toolCall") or {}
    name = tool_call.get("name", "")
    args = tool_call.get("args") or {}
    workspaces = payload.get("workspacePaths") or []

    if name == "run_command":
        verdict = check_command(str(args.get("CommandLine") or ""))
        if verdict is None:
            return {"decision": "ask"}
        decision, reason = verdict
        return {"decision": "force_ask" if decision == "ask" else decision, "reason": reason}

    if name in ("write_file", "edit_file"):
        path = str(args.get("Path") or "")
        verdict = check_write_path(path)
        if verdict is not None:
            return {"decision": verdict[0], "reason": verdict[1]}
        if path and not is_in_workspaces(path, workspaces):
            return {"decision": "ask", "reason": "Write target is outside workspacePaths."}
        return {"decision": "allow"}

    return {"decision": "allow"}


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    if "tool_name" in payload or "hook_event_name" in payload:
        out = evaluate_claude(payload)
        if out is not None:
            print(json.dumps(out))
        return 0

    print(json.dumps(evaluate(payload)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
