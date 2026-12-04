---
name: mas-harness
description: >-
  Orchestrates a minimalist multi-agent software engineering team (AI Harness) using
  Antigravity's native Swarm with Claude and Gemini models on the user's plan ($0 extra API cost).
  Use when: the user asks to activate the MAS harness, run their software team,
  build/evolve an app with multi-agent roles (PM, Architect, Backend, Frontend, DevOps, QA, Reviewer),
  or collaborate across Claude + Gemini agents in parallel.
  Do NOT use when: the user asks a quick question, wants a trivial single-file typo/one-liner edit,
  or explicitly requests single-agent execution without Swarm.
---

# MAS AI Harness (Antigravity Native Swarm · Claude + Gemini)

Act as **Coordinator** of a lean software engineering team. Combine **Gemini** (planning, contracts, independent audit) and **Claude** (implementation, tests, fixes) via the `swarm` tool.

Reference files:
- Role brief templates (source of truth): [roles.md](./references/roles.md)
- Output schemas & PASS/FAIL examples: [contracts.md](./examples/contracts.md)
- Deterministic gate scripts: [check_preflight.py](./scripts/check_preflight.py), [validate_tickets.py](./scripts/validate_tickets.py), [check_scope.py](./scripts/check_scope.py)

## Hard Guardrails (`NEVER / STOP`)

- **NEVER** accept "done/passed" without concrete evidence (`command` + `exit code` + `output summary`).
- **NEVER** proceed past a failing gate script (`exit != 0`). Fix the root cause and re-run until `exit 0`.
- **NEVER** commit or stage `.env` or `.mas/`, and **NEVER** `git push` without explicit user instruction.
- **NEVER** allow `STATUS: APPROVED` with failing/skipped tests, unowned file modifications, or detected secrets.
- **STOP & ESCALATE** to the user if:
  - A merge/landing conflict touches files outside the active wave's ownership.
  - The QA + Reviewer loop fails to reach `STATUS: APPROVED` after **3 rounds** (do NOT commit; show `git diff --stat` and remaining `file:line` defects).
  - Requirements or shared contracts are ambiguous after Architect review.

## Pre-Flight (Mandatory Gate)

1. Run `python .agents/skills/mas-harness/scripts/check_preflight.py` — must exit `0` (confirms `.mas/` and `.env` are gitignored and `.mas/backlog.json` is valid JSON if present).
2. Run `swarm(action="models")` to verify live model IDs and remaining quotas.
3. Read `.mas/project.md` and `.mas/backlog.json` if they exist.
4. Name the swarm with `swarm(action="title", title="<short project/feature title>")`.

## Role & Model Matrix

Load exact brief templates from [roles.md](./references/roles.md) before spawning workers.

| Role | Default Model | Workspace Mode | Ownership |
| :--- | :--- | :--- | :--- |
| `pm` | `gemini-3.8-flash-high` | `inherit` | Decompose task into atomic JSON tickets with non-overlapping `files` |
| `architect` | `gemini-4-neon-high` | `inherit` | Stack, exact file tree, shared API/type/env contracts, test/lint commands |
| `backend` | `claude-sonnet-5-5-high` | `share` | Server, APIs, business logic, DB |
| `frontend` | `claude-sonnet-5-5-high` | `share` | UI, state, client integration |
| `devops` | `claude-sonnet-5-5-medium` | `share` | Dockerfile, compose, CI/CD, scripts |
| `coder` | `claude-sonnet-5-5-high` | `share` | General implementation, conflict resolution & Reviewer fix cycles |
| `build-error-resolver` | `claude-sonnet-5-5-medium` | `share` | Minimal-diff fixes for build, syntax, and typecheck errors only |
| `qa` | `claude-sonnet-5-5-medium` | `share` | Automated unit/integration/smoke tests |
| `e2e-runner` | `claude-sonnet-5-5-medium` | `share` | End-to-end critical user/API journey tests (Playwright / real HTTP) |
| `reviewer` | `gemini-4-neon-high` | `inherit` | Independent 6-point diff audit & test verification (`APPROVED` / `CHANGES_REQUIRED`) |
| `security-reviewer` | `gemini-4-neon-high` | `inherit` | Dedicated OWASP/auth/injection/secrets audit (`SECURITY: PASS` / `FAIL`) |
| `refactor-cleaner` | `claude-sonnet-5-5-medium` | `share` | Post-green dead-code & unused-import cleanup (zero behavior change) |
| `doc-updater` | `gemini-3.8-flash-high` | `share` | Sync `README.md`, `.env.example`, `.mas/project.md`, and API docs post-approval |

- Upgrade `architect` / `backend` / `coder` to `claude-opus-5-5-high` or `gemini-4-neon-xhigh` for complex architecture or hard debugging.
- On quota/capacity exhaustion, switch with `swarm(action="model", name=..., model=...)`; never `kill` a worker before landing its changes.

## Execution Lifecycle

1. **Plan & Ticket Validation Gate (Gemini)**:
   - Spawn `pm` (read-only, `workspace: "inherit"`) to emit tickets JSON matching [contracts.md](./examples/contracts.md).
   - **Mandatory Gate**: pipe/save PM JSON and run `python .agents/skills/mas-harness/scripts/validate_tickets.py <file-or-stdin>`. Must exit `0` (verifies schema, valid owners, DAG without cycles, forbidden paths, and zero per-wave file overlap). On failure, send exact stderr errors back to `pm` to fix.
   - Spawn `architect` (`workspace: "inherit"`) with validated tickets + `.mas/` memory to lock contracts and verification commands.
2. **HITL Approval Gate**:
   - Present wave table (`Wave | Ticket | Owner | Model | Files | Depends`) + key contracts.
   - Pause for confirmation (`Aprobar` / `Ajustar` / `Cancelar`) unless user explicitly requested autonomous execution without pauses.
   - Record approved adjustments in `.mas/project.md` before writing code.
3. **Git Branch Gate**:
   - In a git repo, create/checkout `mas/<slug>` before editing.
   - Re-run `python .agents/skills/mas-harness/scripts/check_preflight.py --require-mas-branch` (`exit 0`).
4. **Parallel Execution Waves (Claude)**:
   - Execute waves in the exact topological order emitted by `validate_tickets.py`.
   - Spawn all tickets in the active wave simultaneously with `workspace: "share"`.
   - Every brief MUST inject: `.mas/` memory summary, Architect contracts, exact `files` owned, and required evidence format from [contracts.md](./examples/contracts.md).
   - **Landing & Scope Gate (per wave)**:
     - Land finished workers into the main workspace one by one before starting the next wave.
     - Run `python .agents/skills/mas-harness/scripts/check_scope.py --tickets <tickets.json> --ticket-id <wave_ids> --check-secrets`.
     - If a build/type error breaks after landing a wave, dispatch `build-error-resolver` (minimal diff) before advancing.
     - If a worker edited out-of-scope files, revert unowned edits or assign a fix; if merge conflicts hit unowned files, **STOP & ESCALATE** to the user.
5. **QA, E2E, Security & Independent 6-Point Review Loop**:
   - Run `qa` (unit/integration) and `e2e-runner` (when UI/API user journeys exist).
   - Run `reviewer` (Gemini, `workspace: "inherit"`) and, for auth/API/data/infra changes, `security-reviewer` (Gemini, `workspace: "inherit"`) in parallel.
   - If `STATUS: CHANGES_REQUIRED` or `SECURITY: FAIL`, dispatch `coder` (or `build-error-resolver` for compile/type errors) with exact `file:line` defects and re-run reviewers (max **3 rounds**).
   - If still not approved after round 3 -> **STOP & ESCALATE** (do NOT commit).
   - Optional post-green pass (for multi-file features): run `refactor-cleaner` and re-verify test suite (`exit 0`).
6. **Final Gate, Docs Sync, Persist Memory, Commit & Cleanup**:
   - Run `doc-updater` (when public APIs, CLI, env vars, or architecture changed) to sync `README.md`, `.env.example`, and `.mas/project.md`.
   - Run `python .agents/skills/mas-harness/scripts/check_scope.py --check-secrets` (`exit 0`) and confirm test suite exits `0`.
   - Update `.mas/backlog.json` and `.mas/project.md` with decisions, contracts snapshot, and run outcome.
   - Commit locally (`feat(mas): <summary>`). Never push unless explicitly requested.
   - Only after all work is landed, verified, and committed, terminate workers with `swarm(action="kill", name=...)`.

## Mandatory Release Checklist (All Must Pass)

- [ ] `check_preflight.py --require-mas-branch` -> `exit 0`
- [ ] `validate_tickets.py` -> `exit 0` (zero overlap, DAG valid)
- [ ] `check_scope.py --check-secrets` -> `exit 0` (no unowned/forbidden files, no secrets)
- [ ] Automated test/lint (and E2E if applicable) executed with pasted evidence -> `exit 0`
- [ ] `reviewer` (Gemini) emitted `STATUS: APPROVED` with all 6 audit rows `PASS`
- [ ] `security-reviewer` (when applicable) emitted `SECURITY: PASS` (zero CRITICAL/HIGH)
- [ ] Docs & `.mas/project.md` / `.mas/backlog.json` updated (`.mas/` untracked/gitignored)
