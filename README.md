# MAS AI Harness · Equipo de Software Multiagente

Sistema multiagente (**AI Harness**) para construir, auditar y mantener aplicaciones con **13 roles especializados** (en Antigravity Swarm y Claude Code; 8 core en CLI/Web UI), gates deterministas en Python, hooks de seguridad, memoria persistente por proyecto (`.mas/`), ejecución en paralelo por olas, aprobación humana (HITL) e integración con Git.

Funciona **100% con tu plan de Claude Code (Pro/Max, $0 USD extra en APIs)** y en modo híbrido con Gemini o en Antigravity Swarm.

## Equipo de 13 Roles

### Core (8 · CLI/Web UI + Claude Code + Antigravity Swarm)
| Rol | Responsabilidad |
| :--- | :--- |
| `pm` | Descompone el requerimiento en tickets JSON atómicos y paralelizables |
| `architect` | Diseña arquitectura, archivos sin colisiones, contratos compartidos y comandos de verificación |
| `backend` | Implementa APIs, lógica de negocio y base de datos |
| `frontend` | Implementa UI, vistas y conexión con contratos API |
| `devops` | Dockerfile, compose, CI/CD y despliegue |
| `coder` | Implementación general, resolución de conflictos y corrección de hallazgos |
| `qa` | Escribe y ejecuta pruebas unitarias, integración y smoke |
| `reviewer` | Auditoría independiente de 6 puntos (`Requirements`, `Contracts`, `Scope`, `Edge Cases`, `Security/Secrets`, `Tests/Lint`) -> `STATUS: APPROVED` o `CHANGES_REQUIRED` |

### Especialistas (5 · Claude Code + Antigravity Swarm)
| Rol | Responsabilidad |
| :--- | :--- |
| `security-reviewer` | Auditoría OWASP dedicada: secretos, auth/authz, injection y deps/config (`SECURITY: PASS\|FAIL`) |
| `build-error-resolver` | Repara errores de build/compilación/tipos con diff mínimo sin refactorizar lógica |
| `e2e-runner` | Valida flujos críticos end-to-end (Playwright / HTTP real) |
| `refactor-cleaner` | Limpieza post-verde de dead code, imports huérfanos y duplicación (cero cambios de comportamiento) |
| `doc-updater` | Sincroniza `README.md`, `.env.example`, contratos y `.mas/project.md` tras `APPROVED` |

## Flujo & Gates Deterministas

`Pre-flight (check_preflight.py) -> PM -> validate_tickets.py -> Architect -> [Aprobación Humana] -> Rama mas/* -> Olas Paralelas + check_scope.py (+ build-error-resolver) -> QA + E2E -> Reviewer + Security Reviewer <-> Coder (máx 3 rondas) -> Refactor Cleaner -> Doc Updater -> Commit Git -> .mas/`

### Blindaje de Skills (`.agents/`)
- **Skill:** `.agents/skills/mas-harness/SKILL.md` (triggers positivos/negativos, guardrails `NEVER/STOP`, escalado automático tras 3 rondas).
- **Fuente única de briefs y contratos:** `.agents/skills/mas-harness/references/roles.md` y `.agents/skills/mas-harness/examples/contracts.md`.
- **Scripts de validación (`exit 0/1`):**
  - `scripts/check_preflight.py` — verifica `.mas/` y `.env` en `.gitignore`, JSON de backlog y rama `mas/*`.
  - `scripts/validate_tickets.py` — valida esquema JSON, rutas prohibidas, ciclos DAG y cero solape de `files` por ola.
  - `scripts/check_scope.py` — bloquea cambios fuera de ownership y escanea secretos hardcodeados (`--check-secrets`).
  - `scripts/safety_hook.py` + `.agents/hooks.json` — hook `PreToolUse` que bloquea ediciones a `.env` (`mas-protect-env` activo; `mas-safety-cmd` opt-in para `git push`/destructivos).

---

## Inicio Rápido (Solo Claude · Plan Pro/Max · $0 USD)

Requisitos: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), y [Claude Code CLI](https://claude.ai/code) logueado con tu cuenta.

```powershell
git clone https://github.com/Jarias-confector/MAS.git
cd MAS
uv sync
Copy-Item .env.example .env
claude auth login
```

### 1. Web UI (recomendado)
```powershell
uv run mas-ui -w ../tu_proyecto
# Abrir http://127.0.0.1:8765
```
Incluye stream en vivo (SSE), botones de aprobación HITL, tablero de Backlog, decisiones `.mas/`, Git diff/branch, explorador de archivos y selector de rol individual (`@backend`, `@qa`, `@reviewer`, etc.).

### 2. CLI Interactiva
```powershell
uv run mas -w ../tu_proyecto
```
Comandos dentro de la CLI: `<tarea>`, `@pm/@architect/@backend/@frontend/@devops/@coder/@qa/@reviewer <prompt>`, `/team`, `/backlog`, `/memory`, `/decide <texto>`, `/git`, `/auto`.

Modo 1 comando (sin pausa humana):
```powershell
uv run mas -w ../tu_proyecto -y "Crea endpoint de salud con test"
```

### 3. Directo en Claude Code (sin Python)
Copia `.claude/agents/`, `CLAUDE.md` y `.agents/skills/mas-harness/` a cualquier repo y abre `claude` — tendrás los **13 subagentes** y los scripts de validación listos.

### 4. Antigravity Swarm (Claude + Gemini en paralelo)
Copia `.agents/skills/mas-harness/` a `~/.gemini/config/skills/mas-harness/` (y opcionalmente `.agents/hooks.json`) para usar el Swarm nativo de Antigravity en cualquier proyecto.

---

## Modo Híbrido (Opcional: Claude + Gemini)

Si además quieres repartir cuota con Gemini, edita `.env`:
```env
MAS_CLAUDE_MODE=cli
MAS_GEMINI_MODE=api
MAS_CLAUDE_ROLES=backend,coder
GEMINI_API_KEY=<tu_key_ai_studio>
```

## Tests

```powershell
uv run pytest
```
