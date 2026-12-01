# MAS AI Harness · Equipo de Software Multiagente

Sistema multiagente (**AI Harness**) para construir, auditar y mantener aplicaciones con un equipo completo de 8 roles especializados, memoria persistente por proyecto (`.mas/`), ejecución en paralelo por olas, aprobación humana (HITL) e integración con Git.

Funciona **100% con tu plan de Claude Code (Pro/Max, $0 USD extra en APIs)** y opcionalmente en modo híbrido con Gemini o en Antigravity Swarm.

## Equipo de 8 Roles

| Rol | Responsabilidad |
| :--- | :--- |
| `pm` | Descompone el requerimiento en tickets atómicos paralelizables |
| `architect` | Diseña arquitectura, archivos sin colisiones y contratos compartidos |
| `backend` | Implementa APIs, lógica de negocio y base de datos |
| `frontend` | Implementa UI, vistas y conexión con contratos API |
| `devops` | Dockerfile, compose, CI/CD y despliegue |
| `coder` | Implementación general y corrección de hallazgos del Reviewer |
| `qa` | Escribe y ejecuta pruebas automatizadas |
| `reviewer` | Audita `git diff`, corre validaciones y emite `STATUS: APPROVED` o `CHANGES_REQUIRED` |

## Flujo

`Memoria (.mas/) -> PM -> Architect -> [Aprobación Humana] -> Rama Git -> Olas Paralelas -> QA -> Reviewer <-> Coder -> Commit Git -> Guardar .mas/`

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
Copia `.claude/agents/` y `CLAUDE.md` a cualquier repo y abre `claude` — tendrás los 8 subagentes nativos listos (`pm`, `architect`, `backend`, `frontend`, `devops`, `coder`, `qa`, `reviewer`).

### 4. Antigravity Swarm (Claude + Gemini en paralelo)
El repo incluye la skill en `.agents/skills/mas-harness/`. Copiar a `~/.gemini/config/skills/mas-harness/` para usar el Swarm nativo de Antigravity en cualquier proyecto.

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
