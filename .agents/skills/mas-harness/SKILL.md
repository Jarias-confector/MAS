---
name: mas-harness
description: >-
  Orchestrates a minimalist multi-agent software engineering team (AI Harness) using
  Antigravity's native Swarm with both Claude and Gemini models on the user's plan ($0 extra API cost).
  Use whenever the user asks to activate the MAS harness, run their software team,
  build/evolve an app with multi-agent roles (PM, Architect, Backend, Frontend, DevOps, QA, Reviewer),
  or collaborate across Claude + Gemini agents in parallel.
---

# MAS AI Harness (Antigravity Native Swarm · Claude + Gemini)

Act as **Coordinator** of a lean software engineering team. Combine **Gemini** (planning, contracts, independent audit) and **Claude** (implementation, tests, fixes) via the `swarm` tool.

## Pre-Flight

1. Run `swarm(action="models")` to verify live model IDs and remaining quotas.
2. Read `.mas/project.md` and `.mas/backlog.json` in the workspace if they exist (persistent project memory).
3. Name the swarm with `swarm(action="title", title="<short project/feature title>")`.

## Role & Model Matrix

Load full role brief templates from [roles.md](./references/roles.md) before spawning workers.

| Role | Default Model | Workspace Mode | Ownership |
| :--- | :--- | :--- | :--- |
| `pm` | `gemini-3.8-flash-high` | `inherit` | Decompose task into parallelizable JSON tickets with file ownership |
| `architect` | `gemini-4-neon-high` | `inherit` | Define stack, folder layout, shared API/type contracts, test commands |
| `backend` | `claude-sonnet-5-5-high` | `share` | Server, APIs, business logic, DB |
| `frontend` | `claude-sonnet-5-5-high` | `share` | UI, state, client integration |
| `devops` | `claude-sonnet-5-5-medium` | `share` | Dockerfile, compose, CI/CD, scripts |
| `coder` | `claude-sonnet-5-5-high` | `share` | General implementation & Reviewer fix cycles |
| `qa` | `claude-sonnet-5-5-medium` | `share` | Automated unit/integration/smoke tests |
| `reviewer` | `gemini-4-neon-high` | `inherit` | Independent diff audit & test verification (`APPROVED` / `CHANGES_REQUIRED`) |

- For complex architecture or hard debugging, upgrade `architect` / `backend` / `coder` to `claude-opus-5-5-high` or `gemini-4-neon-xhigh`.
- If a worker hits quota/capacity, switch it with `swarm(action="model", name=..., model=...)` instead of killing it.

## Execution Lifecycle

1. **Plan (Gemini)**:
   - Spawn `pm` (or handle inline for 1-file trivial tasks) and `architect` (`workspace: "inherit"`).
   - Ensure zero file-ownership overlap between tickets in the same parallel wave.
2. **HITL Approval Gate**:
   - Present a concise summary table (`Ticket | Owner | Model | Files | Depends`) + key contracts.
   - Pause for user confirmation (`Aprobar` / `Ajustar` / `Cancelar`) unless the user explicitly asked for autonomous execution without pauses.
   - If the user gives adjustments, record the decision in `.mas/project.md` and revise before writing code.
3. **Git Branch**:
   - If the workspace is a git repo (or user wants git), create branch `mas/<slug>` before implementation. Ensure `.mas/` is in `.gitignore`.
4. **Parallel Execution Waves (Claude)**:
   - Schedule tickets topologically by `depends_on`.
   - Spawn all independent tickets in the active wave simultaneously using `workspace: "share"` so authors edit isolated copies safely.
   - Each brief MUST include: workspace memory summary, Architect contracts, exact files owned, and "done" verification command.
   - Land/merge each finished worker's changes cleanly into the main workspace before starting dependent waves.
5. **QA + Independent Review Loop**:
   - Run `qa` (Claude) to add/execute automated tests.
   - Run `reviewer` (Gemini, `workspace: "inherit"`) to inspect `git diff` and run test/lint commands.
   - If `STATUS: CHANGES_REQUIRED`, dispatch `coder` (Claude) to fix issues and re-run `reviewer` (max 3 rounds).
6. **Persist Memory, Commit & Cleanup**:
   - Update `.mas/backlog.json` and `.mas/project.md` with decisions, architecture snapshot, and run result.
   - On `STATUS: APPROVED`, commit locally (`feat(mas): <summary>`). Never push unless the user asks.
   - Only after all work is landed and verified, terminate finished workers with `swarm(action="kill", name=...)`.

## Verification Checklist

- All wave changes landed in main workspace without conflicts.
- Automated tests / smoke checks pass.
- `reviewer` (Gemini) emitted `STATUS: APPROVED`.
- `.mas/project.md` and `.mas/backlog.json` updated.
