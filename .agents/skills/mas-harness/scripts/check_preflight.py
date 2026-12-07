#!/usr/bin/env python3
"""Pre-flight verification gate for MAS harness runs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="MAS harness pre-flight checks.")
    parser.add_argument("--cwd", default=".", help="Workspace root directory")
    parser.add_argument(
        "--require-mas-branch",
        action="store_true",
        help="Fail if current git branch does not start with 'mas/'",
    )
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help="Fail if working tree has uncommitted changes",
    )
    args = parser.parse_args()

    root = Path(args.cwd).resolve()
    errors: list[str] = []
    warnings: list[str] = []
    info: dict[str, object] = {"workspace": str(root)}

    # 1. Check persistent memory files if present
    mas_dir = root / ".mas"
    project_md = mas_dir / "project.md"
    backlog_json = mas_dir / "backlog.json"
    info["has_project_memory"] = project_md.exists()
    info["has_backlog"] = backlog_json.exists()

    if backlog_json.exists():
        try:
            json.loads(backlog_json.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f".mas/backlog.json is invalid JSON: {exc}")

    # 2. Check git state if workspace is a git repo
    in_git = run_git(root, "rev-parse", "--is-inside-work-tree")
    is_git_repo = in_git.returncode == 0 and in_git.stdout.strip() == "true"
    info["is_git_repo"] = is_git_repo

    if is_git_repo:
        # symbolic-ref also works on an unborn branch (fresh repo without commits).
        branch = run_git(root, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip() or "HEAD (detached)"
        info["branch"] = branch

        if args.require_mas_branch and not branch.startswith("mas/"):
            errors.append(f"Current branch is '{branch}'; expected 'mas/<slug>'.")

        # Verify .mas/ and .env are gitignored
        for protected in (".mas/", ".env"):
            chk = run_git(root, "check-ignore", "-q", protected)
            if chk.returncode != 0:
                errors.append(f"'{protected}' is NOT ignored by .gitignore.")

        # Check dirty tree
        status = run_git(root, "status", "--porcelain")
        dirty_lines = [line for line in status.stdout.splitlines() if line.strip()]
        info["dirty_files_count"] = len(dirty_lines)
        if dirty_lines:
            if args.require_clean:
                errors.append(f"Working tree is dirty ({len(dirty_lines)} changed/untracked entries).")
            else:
                warnings.append(f"Working tree has {len(dirty_lines)} uncommitted entries.")

    report = {"status": "FAIL" if errors else "OK", "info": info, "warnings": warnings, "errors": errors}
    print(json.dumps(report, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
