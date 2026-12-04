#!/usr/bin/env python3
"""Install the universal MAS AI Harness (skills, scripts, hooks, and multi-AI adapters) into any repo."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

VALID_ADAPTERS = ("agents", "antigravity", "claude", "cursor", "copilot")


def find_mas_root() -> Path:
    # scripts/ -> mas-harness/ -> skills/ -> .agents/ -> MAS root
    return Path(__file__).resolve().parents[4]


def copy_file(src: Path, dst: Path, force: bool, actions: list[str]) -> None:
    if not src.exists():
        return
    if dst.exists() and not force:
        actions.append(f"SKIP (exists): {dst}")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    actions.append(f"COPY: {dst}")


def copy_tree(src_dir: Path, dst_dir: Path, force: bool, actions: list[str]) -> None:
    if not src_dir.is_dir():
        return
    for item in sorted(src_dir.rglob("*")):
        if item.is_dir() or "__pycache__" in item.parts or item.suffix == ".pyc":
            continue
        rel = item.relative_to(src_dir)
        copy_file(item, dst_dir / rel, force, actions)


def ensure_gitignore(target: Path, actions: list[str]) -> None:
    gi = target / ".gitignore"
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    needed = [".mas/", ".env"]
    missing = [entry for entry in needed if entry not in existing]
    if not missing:
        return
    with gi.open("a", encoding="utf-8") as fh:
        if existing and existing[-1].strip():
            fh.write("\n")
        for entry in missing:
            fh.write(f"{entry}\n")
    actions.append(f"UPDATE .gitignore (+{', '.join(missing)})")


def install(target: Path, adapters: set[str], force: bool) -> list[str]:
    mas_root = find_mas_root()
    target = target.resolve()
    if not target.exists():
        raise FileNotFoundError(f"Target directory does not exist: {target}")
    if target == mas_root:
        raise ValueError("Target directory is the MAS source repository itself.")

    actions: list[str] = []

    # Core skill + scripts + references + examples (always installed as single source of truth)
    copy_tree(
        mas_root / ".agents" / "skills" / "mas-harness",
        target / ".agents" / "skills" / "mas-harness",
        force,
        actions,
    )

    if "antigravity" in adapters:
        copy_file(mas_root / ".agents" / "hooks.json", target / ".agents" / "hooks.json", force, actions)
    if "agents" in adapters:
        copy_file(mas_root / "AGENTS.md", target / "AGENTS.md", force, actions)
    if "claude" in adapters:
        copy_file(mas_root / "CLAUDE.md", target / "CLAUDE.md", force, actions)
        copy_tree(mas_root / ".claude" / "agents", target / ".claude" / "agents", force, actions)
    if "cursor" in adapters:
        copy_tree(mas_root / ".cursor" / "rules", target / ".cursor" / "rules", force, actions)
    if "copilot" in adapters:
        copy_file(
            mas_root / ".github" / "copilot-instructions.md",
            target / ".github" / "copilot-instructions.md",
            force,
            actions,
        )

    ensure_gitignore(target, actions)
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="Install MAS AI Harness into a target repository.")
    parser.add_argument("target", help="Path to target repository")
    parser.add_argument(
        "--adapters",
        default="all",
        help=f"Comma-separated adapters ({','.join(VALID_ADAPTERS)}) or 'all' (default: all)",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing files")
    args = parser.parse_args()

    if args.adapters.strip().lower() == "all":
        selected = set(VALID_ADAPTERS)
    else:
        selected = {a.strip().lower() for a in args.adapters.split(",") if a.strip()}
        unknown = selected - set(VALID_ADAPTERS)
        if unknown:
            print(f"FAIL: unknown adapters {sorted(unknown)} (valid: {VALID_ADAPTERS})", file=sys.stderr)
            return 1

    try:
        actions = install(Path(args.target), selected, args.force)
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    for line in actions:
        print(line)
    print(f"OK: installed MAS harness ({len(actions)} actions) into {Path(args.target).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
