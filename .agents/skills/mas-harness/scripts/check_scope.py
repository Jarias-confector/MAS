#!/usr/bin/env python3
"""Verify git diff stays strictly within allowed file ownership and contains no obvious secrets."""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_PATHS = {".env"}
FORBIDDEN_PREFIXES = (".mas/",)
ENV_TEMPLATE_NAMES = {".env.example", ".env.sample", ".env.template"}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/Anthropic key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]


def norm_path(p: str) -> str:
    return posixpath.normpath(p.strip().replace("\\", "/"))


def is_forbidden(path: str) -> bool:
    """True for paths a MAS run must never create, modify or commit."""
    p = norm_path(path)
    base = posixpath.basename(p)
    if base == ".env" or (base.startswith(".env.") and base not in ENV_TEMPLATE_NAMES):
        return True
    return p in FORBIDDEN_PATHS or any(p.startswith(pref) for pref in FORBIDDEN_PREFIXES)


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def get_changed_files(root: Path, base_ref: str | None) -> list[str]:
    files: set[str] = set()
    if base_ref:
        diff = run_git(root, "diff", "--name-only", f"{base_ref}...HEAD")
        for line in diff.stdout.splitlines():
            if line.strip():
                files.add(norm_path(line))
    status = run_git(root, "status", "--porcelain", "-uall")
    for line in status.stdout.splitlines():
        if not line.strip():
            continue
        raw = line[3:].strip()
        if " -> " in raw:
            raw = raw.split(" -> ", 1)[1].strip()
        files.add(norm_path(raw.strip('"')))
    return sorted(files)


def scan_secrets(root: Path, files: list[str]) -> list[str]:
    findings: list[str] = []
    for rel in files:
        target = root / rel
        if not target.is_file():
            continue
        try:
            text = target.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno}: potential {label}")
    return findings


def load_allowed_from_tickets(path: Path, ticket_ids: list[str] | None) -> set[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    allowed: set[str] = set()
    wanted = set(ticket_ids) if ticket_ids else None
    for item in data:
        if wanted is None or item.get("id") in wanted:
            for f in item.get("files", []):
                allowed.add(norm_path(f))
    return allowed


def main() -> int:
    parser = argparse.ArgumentParser(description="Check MAS diff scope and secrets.")
    parser.add_argument("--cwd", default=".", help="Workspace root directory")
    parser.add_argument("--base", default=None, help="Optional git base ref (e.g. main)")
    parser.add_argument("--allowed", nargs="*", default=None, help="Explicit allowed relative file paths")
    parser.add_argument("--tickets", default=None, help="Path to tickets JSON file")
    parser.add_argument("--ticket-id", nargs="*", default=None, help="Filter ticket IDs from --tickets")
    parser.add_argument("--check-secrets", action="store_true", help="Scan changed files for hardcoded secrets")
    args = parser.parse_args()

    root = Path(args.cwd).resolve()
    changed = get_changed_files(root, args.base)
    errors: list[str] = []

    for f in changed:
        if is_forbidden(f):
            errors.append(f"Forbidden file modified/untracked: {f}")

    allowed: set[str] | None = None
    if args.allowed is not None or args.tickets is not None:
        allowed = set()
        if args.allowed:
            allowed.update(norm_path(f) for f in args.allowed)
        if args.tickets:
            try:
                allowed.update(load_allowed_from_tickets(Path(args.tickets), args.ticket_id))
            except Exception as exc:
                print(f"FAIL: could not load tickets from {args.tickets}: {exc}", file=sys.stderr)
                return 1

        out_of_scope = [f for f in changed if f not in allowed]
        for f in out_of_scope:
            errors.append(f"Out-of-scope file changed: {f}")

    secret_findings: list[str] = []
    if args.check_secrets:
        secret_findings = scan_secrets(root, changed)
        errors.extend(secret_findings)

    report = {
        "status": "FAIL" if errors else "OK",
        "changed_files": changed,
        "errors": errors,
    }
    print(json.dumps(report, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
