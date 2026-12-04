#!/usr/bin/env python3
"""Antigravity PreToolUse safety hook for MAS harness.

Reads hook JSON payload from stdin and outputs PreToolUse decision JSON to stdout.
Blocks destructive git ops and edits to .env; forces confirmation on git push.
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
    ("deleting .git blocked", re.compile(r"\b(rm|rmdir|Remove-Item)\b.*\.git\b", re.IGNORECASE)),
]

ASK_CMD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("MAS policy: confirm before git push", re.compile(r"\bgit\s+push\b", re.IGNORECASE)),
]


def is_protected_env_path(path: str) -> bool:
    base = os.path.basename(path.replace("\\", "/")).lower()
    return base == ".env" or (base.startswith(".env.") and base != ".env.example")


def is_in_workspaces(path: str, workspace_paths: list[str]) -> bool:
    if not workspace_paths:
        return False
    target = os.path.normcase(os.path.abspath(path))
    for ws in workspace_paths:
        root = os.path.normcase(os.path.abspath(ws))
        if target == root or target.startswith(root + os.sep):
            return True
    return False


def evaluate(payload: dict) -> dict:
    tool_call = payload.get("toolCall") or {}
    name = tool_call.get("name", "")
    args = tool_call.get("args") or {}
    workspaces = payload.get("workspacePaths") or []

    if name == "run_command":
        cmd = str(args.get("CommandLine") or "")
        for reason, pattern in BLOCKED_CMD_PATTERNS:
            if pattern.search(cmd):
                return {"decision": "deny", "reason": f"MAS safety gate: {reason}."}
        for reason, pattern in ASK_CMD_PATTERNS:
            if pattern.search(cmd):
                return {"decision": "force_ask", "reason": reason}
        return {"decision": "ask"}

    if name in ("write_file", "edit_file"):
        path = str(args.get("Path") or "")
        if path and is_protected_env_path(path):
            return {
                "decision": "deny",
                "reason": "MAS safety gate: modifying .env files is forbidden.",
            }
        if path and not is_in_workspaces(path, workspaces):
            return {"decision": "ask", "reason": "Write target is outside workspacePaths."}
        return {"decision": "allow"}

    return {"decision": "allow"}


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}
    print(json.dumps(evaluate(payload)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
