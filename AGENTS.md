# MAS AI Harness · Universal Agent Instructions (`AGENTS.md`)

Compatible with any AI coding assistant (Codex, Cursor, Claude Code, Antigravity, OpenCode, GitHub Copilot, Gemini CLI, Windsurf).

**Single Source of Truth:**
- Workflow & guardrails: `.agents/skills/mas-harness/SKILL.md`
- 13 role contracts: `.agents/skills/mas-harness/references/roles.md`
- Output schemas (PASS/FAIL): `.agents/skills/mas-harness/examples/contracts.md`

## Mandatory Execution Order

1. **Pre-Flight Gate**: Run `python .agents/skills/mas-harness/scripts/check_preflight.py` (`exit 0` required). Read `.mas/project.md` and `.mas/backlog.json` if present.
2. **Plan + Ticket Gate**:
   - Act as `pm` (read-only): decompose request into atomic tickets JSON (`id`, `title`, `owner`, `depends_on`, `files`, `description`).
   - Validate with `python .agents/skills/mas-harness/scripts/validate_tickets.py <file-or-stdin>` (`exit 0` required — enforces DAG, valid paths, zero wave file overlap).
   - Act as `architect` (read-only): define minimal stack, exact file ownership, shared API/type/env contracts, edge cases, and verification commands.
3. **Human Approval Gate (HITL)**: Present wave table + contracts and wait for confirmation unless user explicitly requested autonomous execution.
4. **Git Branch**: Create/checkout `mas/<slug>` and verify `python .agents/skills/mas-harness/scripts/check_preflight.py --require-mas-branch`.
5. **Parallel Waves**: Execute tickets by wave (`backend`, `frontend`, `devops`, `coder`) strictly within assigned `files`. After each wave run `python .agents/skills/mas-harness/scripts/check_scope.py --tickets <tickets.json> --ticket-id <ids> --check-secrets`. If build/type errors occur, use `build-error-resolver` (minimal diff).
6. **QA, E2E & Dual Audit Loop**:
   - Run `qa` (unit/integration) + `e2e-runner` (if UI/API journeys exist).
   - Run `reviewer` (6-point audit -> `STATUS: APPROVED|CHANGES_REQUIRED`) + `security-reviewer` (auth/API/data/infra -> `SECURITY: PASS|FAIL`).
   - Fix defects via `coder` (max 3 rounds). If round 3 fails -> **STOP & ESCALATE** without committing.
   - Optional post-green pass: `refactor-cleaner` (re-verify tests `exit 0`).
7. **Docs, Memory & Local Commit**: Sync docs via `doc-updater`, update `.mas/project.md` + `.mas/backlog.json`, verify `check_scope.py --check-secrets` (`exit 0`), and commit locally.

## Hard Guardrails (`NEVER / STOP`)
- **NEVER** claim success without pasting `command -> exit code -> output summary`.
- **NEVER** bypass a failing validation script (`exit != 0`).
- **NEVER** edit or commit `.env` or `.mas/`, and **NEVER** `git push` without explicit user approval.
