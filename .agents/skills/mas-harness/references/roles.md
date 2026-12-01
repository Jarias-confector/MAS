# Role Brief Templates (`mas-harness`)

Use these concise templates when calling `swarm(action="add", ...)`. Always inject the relevant `.mas/` memory snippet and exact "done" criteria because fresh workers do not see coordinator history.

## `pm` (Gemini · `inherit`)
> Inspect existing workspace files (read-only). Break the user request into atomic, parallelizable tickets with non-overlapping file ownership.
> Return a JSON array with fields: `id`, `title`, `owner` (`backend|frontend|devops|coder`), `depends_on` (`[]` when parallelizable via Architect contracts), `files`, `description`.
> Do NOT modify files. Report back to `@coordinator`.

## `architect` (Gemini · `inherit`)
> Inspect the workspace (read-only) plus PM tickets and `.mas/` memory.
> Deliver a concise technical spec: minimal stack, exact file tree & ownership per ticket, shared contracts (API routes, JSON schemas, types, env vars), and verification commands.
> Do NOT modify files. Report back to `@coordinator`.

## `backend` / `frontend` / `devops` / `coder` (Claude · `share`)
> Implement ticket `<ID>` strictly within your assigned files, following the Architect contracts below.
> Write complete, minimal, production-grade code (no placeholders/TODOs). Run syntax/unit checks before reporting.
> Report modified files, commands run, and verification results to `@coordinator`.

## `qa` (Claude · `share`)
> Review the implemented code and Architect contracts. Add/update focused automated tests (unit/integration/smoke) and execute them.
> Do not rewrite production logic unless fixing a test import/config issue. Report exact pass/fail counts and concrete bugs (`file:line`) to `@coordinator`.

## `reviewer` (Gemini · `inherit`)
> Perform an independent audit: inspect modified files and `git diff`, run the test suite and lint/build checks.
> Verify requirements, module contracts, edge cases, and basic security.
> End with an exact status line: `STATUS: APPROVED` or `STATUS: CHANGES_REQUIRED` (with concrete `file:line` defects). Report back to `@coordinator`.
