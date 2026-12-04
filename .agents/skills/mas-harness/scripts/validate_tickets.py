#!/usr/bin/env python3
"""Validate MAS PM ticket JSON: schema, owners, paths, DAG cycles, and per-wave file overlaps."""

from __future__ import annotations

import argparse
import json
import posixpath
import sys
from collections import defaultdict, deque
from pathlib import Path

VALID_OWNERS = {"backend", "frontend", "devops", "coder"}
REQUIRED_KEYS = {"id", "title", "owner", "depends_on", "files", "description"}
FORBIDDEN_PATHS = {".env", ".git"}
FORBIDDEN_PREFIXES = (".mas/", ".git/")


def normalize_path(raw: str) -> tuple[str | None, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return None, "empty file path"
    p = raw.strip().replace("\\", "/")
    if p.startswith("/") or (len(p) >= 2 and p[1] == ":"):
        return None, f"absolute path not allowed: {raw}"
    norm = posixpath.normpath(p)
    if norm in (".", "..") or norm.startswith("../"):
        return None, f"path traversal not allowed: {raw}"
    if norm in FORBIDDEN_PATHS or any(norm.startswith(pref) for pref in FORBIDDEN_PREFIXES):
        return None, f"forbidden file path: {raw}"
    return norm, None


def validate_tickets(data: object) -> tuple[list[str], list[list[str]]]:
    errors: list[str] = []
    if not isinstance(data, list) or not data:
        return ["Root JSON must be a non-empty array of tickets."], []

    by_id: dict[str, dict] = {}
    norm_files: dict[str, set[str]] = {}

    for idx, item in enumerate(data):
        ctx = f"ticket[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{ctx}: must be an object")
            continue
        missing = REQUIRED_KEYS - set(item.keys())
        if missing:
            errors.append(f"{ctx}: missing keys {sorted(missing)}")
            continue

        tid = item["id"]
        if not isinstance(tid, str) or not tid.strip():
            errors.append(f"{ctx}: 'id' must be a non-empty string")
            continue
        ctx = f"ticket[{tid}]"
        if tid in by_id:
            errors.append(f"{ctx}: duplicate ticket id")
            continue
        by_id[tid] = item

        if not isinstance(item["title"], str) or not item["title"].strip():
            errors.append(f"{ctx}: 'title' must be a non-empty string")
        if not isinstance(item["description"], str) or not item["description"].strip():
            errors.append(f"{ctx}: 'description' must be a non-empty string")
        if item["owner"] not in VALID_OWNERS:
            errors.append(f"{ctx}: invalid owner '{item['owner']}' (allowed: {sorted(VALID_OWNERS)})")

        deps = item["depends_on"]
        if not isinstance(deps, list) or not all(isinstance(d, str) and d.strip() for d in deps):
            errors.append(f"{ctx}: 'depends_on' must be a list of ticket IDs")

        files = item["files"]
        if not isinstance(files, list) or not files:
            errors.append(f"{ctx}: 'files' must be a non-empty list")
        else:
            fset: set[str] = set()
            for f in files:
                norm, err = normalize_path(f)
                if err:
                    errors.append(f"{ctx}: {err}")
                elif norm is not None:
                    fset.add(norm)
            norm_files[tid] = fset

    if errors:
        return errors, []

    # Validate dependency references and compute topological waves (Kahn's algorithm)
    indegree: dict[str, int] = {tid: 0 for tid in by_id}
    dependents: dict[str, list[str]] = defaultdict(list)

    for tid, item in by_id.items():
        seen_deps: set[str] = set()
        for dep in item["depends_on"]:
            if dep == tid:
                errors.append(f"ticket[{tid}]: cannot depend on itself")
            elif dep not in by_id:
                errors.append(f"ticket[{tid}]: unknown dependency '{dep}'")
            elif dep not in seen_deps:
                seen_deps.add(dep)
                dependents[dep].append(tid)
                indegree[tid] += 1

    if errors:
        return errors, []

    waves: list[list[str]] = []
    ready = deque(sorted(tid for tid, deg in indegree.items() if deg == 0))
    visited = 0

    while ready:
        wave = list(ready)
        ready.clear()
        waves.append(wave)
        next_ready: list[str] = []
        for tid in wave:
            visited += 1
            for nxt in dependents[tid]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    next_ready.append(nxt)
        ready.extend(sorted(next_ready))

    if visited != len(by_id):
        cyclic = sorted(tid for tid, deg in indegree.items() if deg > 0)
        errors.append(f"Dependency cycle detected involving: {cyclic}")
        return errors, []

    # Enforce zero file-ownership overlap within each parallel wave
    for w_idx, wave in enumerate(waves, start=1):
        owner_map: dict[str, list[str]] = defaultdict(list)
        for tid in wave:
            for f in norm_files.get(tid, set()):
                owner_map[f].append(tid)
        for f, tids in sorted(owner_map.items()):
            if len(tids) > 1:
                errors.append(
                    f"Wave {w_idx} file overlap on '{f}' between tickets {tids} "
                    f"(add dependency or split file ownership)"
                )

    return errors, waves


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate MAS PM tickets JSON.")
    parser.add_argument("source", help="Path to tickets JSON file, or '-' for stdin")
    args = parser.parse_args()

    try:
        raw = sys.stdin.read() if args.source == "-" else Path(args.source).read_text(encoding="utf-8")
        data = json.loads(raw)
    except Exception as exc:
        print(f"FAIL: invalid JSON input: {exc}", file=sys.stderr)
        return 1

    errors, waves = validate_tickets(data)
    if errors:
        print("FAIL: ticket validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    result = {
        "status": "OK",
        "ticket_count": len(data),
        "waves": [{"wave": i + 1, "tickets": w} for i, w in enumerate(waves)],
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
