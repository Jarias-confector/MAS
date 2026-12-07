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
  - `scripts/safety_hook.py` — hook `PreToolUse` que bloquea ediciones a `.env`, force-push, `reset --hard`, `clean -f` y borrar `.git`, y pide confirmación en `git push`.
    - **Claude Code:** activo vía `.claude/settings.json` (`Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit`). Nunca auto-aprueba: solo niega o pide confirmación. `install_mas.py --adapters claude` lo fusiona en el `settings.json` del proyecto destino sin pisar tu configuración.
    - **Antigravity:** `.agents/hooks.json` (`mas-protect-env` activo; `mas-safety-cmd` opt-in).

### Gates en CLI / Web UI (`uv run mas`, `uv run mas-ui`)
El orquestador Python ejecuta los mismos scripts (cargados desde `.agents/skills/mas-harness/scripts/`, incluidos en el wheel como `mas/_harness_scripts`):
1. **`validate_tickets`** sobre el JSON del PM. Si falla, los errores vuelven al PM (máx. 3 intentos); si sigue fallando -> **ESCALATED**, sin escribir código.
2. **`check_preflight --require-mas-branch`** tras crear la rama `mas/*` (`.env` y `.mas/` deben estar en `.gitignore`).
3. **`check_scope --tickets --check-secrets` por ola:** solo pueden cambiar los `files` de los tickets de la ola (se ignoran artefactos como `__pycache__/`, `node_modules/`, `dist/`). Una violación detiene el run -> **ESCALATED**, sin commit.
4. **`check_scope --check-secrets` final:** aunque el Reviewer diga `APPROVED`, si hay secretos o archivos prohibidos el hallazgo vuelve al `coder`; solo se commitea con todo en verde.

`RunSummary.escalated` / `gate_errors` se muestran en la CLI, en la Web UI y en `.mas/runs/*.json`.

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

### 3. Instalar en cualquier proyecto y cualquier IA (1 comando)
Incluye adaptadores universales: `AGENTS.md` (Codex, Cursor, OpenCode, Windsurf, Gemini CLI), `.claude/agents/` + `CLAUDE.md` (Claude Code), `.agents/` (Antigravity Swarm), `.cursor/rules/` (Cursor) y `.github/copilot-instructions.md` (GitHub Copilot).

```powershell
python .agents/skills/mas-harness/scripts/install_mas.py ../tu_proyecto
# o solo adaptadores específicos:
python .agents/skills/mas-harness/scripts/install_mas.py ../tu_proyecto --adapters agents,cursor,claude
```

---

## Modo Universal (Cualquier IA en Python CLI/Web UI)

Configura `.env` con `MAS_DEFAULT_PROVIDER` (global) o `MAS_ROLE_PROVIDERS` (por rol). Proveedores soportados: `claude`, `gemini`, `openai` (cualquier API OpenAI-compatible), `codex-cli`, `custom-cli`.

```env
# Ejemplo 1: OpenAI / OpenRouter / DeepSeek / Groq / Mistral
MAS_DEFAULT_PROVIDER=openai
OPENAI_BASE_URL=https://openrouter.ai/api/v1
OPENAI_API_KEY=<tu_key>
OPENAI_MODEL=anthropic/claude-sonnet-4

# Ejemplo 2: Ollama local ($0, sin API key)
MAS_DEFAULT_PROVIDER=openai
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=qwen2.5-coder

# Ejemplo 3: Mezclar IAs por rol (incluyendo Codex CLI u otro CLI)
MAS_ROLE_PROVIDERS=pm:gemini,architect:openai,backend:codex-cli,reviewer:claude
```

## Tests

```powershell
uv run pytest
```
