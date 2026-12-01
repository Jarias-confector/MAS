# MAS AI Harness · Flujo de Equipo para Claude Code

Cuando el usuario pida trabajar con el equipo / harness sobre una feature o auditoría, sigue este orden usando los subagentes en `.claude/agents/`:

1. **Plan**: invoca `pm` (tickets JSON paralelizables) + `architect` (contratos y archivos sin colisiones).
2. **Gate humano (HITL)**: muestra tabla de tickets y contratos y pide confirmación antes de escribir código (salvo que el usuario pida modo directo).
3. **Rama Git**: crea rama `mas/<slug>` antes de editar.
4. **Olas paralelas**: lanza `backend`, `frontend`, `devops` o `coder` en paralelo para tickets sin dependencias mutuas.
5. **Calidad y Review**: corre `qa` (tests) y luego `reviewer` (`STATUS: APPROVED` o ciclo con `coder` hasta aprobar, máx 3 rondas).
6. **Memoria**: registra decisiones relevantes en `.mas/project.md` (sin commitear `.mas/` ni `.env`).
