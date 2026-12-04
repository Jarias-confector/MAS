# MAS AI Harness Instructions (GitHub Copilot)

When executing multi-step features, refactors, or audits, follow `AGENTS.md` and `.agents/skills/mas-harness/SKILL.md`.

- Role contracts: `.agents/skills/mas-harness/references/roles.md`
- Output schemas: `.agents/skills/mas-harness/examples/contracts.md`
- Mandatory gates (`exit 0`):
  - `python .agents/skills/mas-harness/scripts/check_preflight.py`
  - `python .agents/skills/mas-harness/scripts/validate_tickets.py <tickets.json>`
  - `python .agents/skills/mas-harness/scripts/check_scope.py --check-secrets`
- Never claim pass/done without command + exit code evidence. Never edit `.env`/`.mas/` or push without explicit approval.
