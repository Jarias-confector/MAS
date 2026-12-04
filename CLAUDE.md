# MAS AI Harness · Flujo de Equipo para Claude Code

Fuente de verdad de contratos y scripts: `.agents/skills/mas-harness/` ([SKILL.md](.agents/skills/mas-harness/SKILL.md), [roles.md](.agents/skills/mas-harness/references/roles.md), [contracts.md](.agents/skills/mas-harness/examples/contracts.md)).

Cuando el usuario pida trabajar con el equipo / harness sobre una feature o auditoría, sigue este orden usando los subagentes en `.claude/agents/`:

1. **Pre-flight**: ejecuta `python .agents/skills/mas-harness/scripts/check_preflight.py` (`exit 0`).
2. **Plan + Validación**: invoca `pm` (tickets JSON) y valida con `python .agents/skills/mas-harness/scripts/validate_tickets.py` (`exit 0`); luego invoca `architect` (contratos, edge cases y comandos de verificación).
3. **Gate humano (HITL)**: muestra tabla de waves/tickets + contratos y pide confirmación antes de escribir código (salvo que el usuario pida modo directo).
4. **Rama Git**: crea rama `mas/<slug>` y valida `check_preflight.py --require-mas-branch`.
5. **Olas paralelas**: lanza `backend`, `frontend`, `devops` o `coder` en paralelo por wave. Tras cada wave valida `python .agents/skills/mas-harness/scripts/check_scope.py --check-secrets` y exige evidencia (`comando -> exit code`). Si falla build/tipos, despacha `build-error-resolver`.
6. **Calidad, E2E, Seguridad y Review**: corre `qa` + `e2e-runner` (si hay flujos UI/API), luego `reviewer` (6 puntos) + `security-reviewer` (si toca auth/API/datos/infra). Si hay hallazgos, ciclo con `coder` (máx. 3 rondas; si falla la 3.ª, **PARAR y escalar** sin commitear). Opcional tras verde: `refactor-cleaner`.
7. **Docs y Memoria**: lanza `doc-updater` (si cambiaron contratos/CLI/env) y registra decisiones en `.mas/project.md` y `.mas/backlog.json` (nunca commitear `.mas/` ni `.env`, nunca `git push` sin confirmación).
