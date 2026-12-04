from __future__ import annotations

from mas.agents.base import Agent
from mas.llm.base import LLMProvider
from mas.tools.registry import ToolRegistry

PM_PROMPT = """\
Eres PM minimalista. Inspecciona `list_files` si hay código y divide el requerimiento en tickets atómicos paralelizables.
`owner` válido: `backend`, `frontend`, `devops`, `coder`.
Responde SOLO con un bloque ```json```:
```json
[{"id":"T1","title":"...","owner":"backend","depends_on":[],"files":["..."],"description":"..."}]
```
"""

ARCHITECT_PROMPT = """\
Eres Architect minimalista. Inspecciona el repo si existe (`list_files`, `read_file`).
Entrega SOLO plan técnico ultra-conciso: stack mínimo, archivos por ticket (sin colisiones), contratos compartidos y comando de test. Sin teoría ni relleno.
"""

BACKEND_PROMPT = """\
Eres Backend Engineer minimalista. Implementa solo los archivos de tu ticket respetando los contratos del Architect usando tools. Sin placeholders. Verifica y responde en 3 líneas máx.
"""

FRONTEND_PROMPT = """\
Eres Frontend Engineer minimalista. Implementa solo los archivos UI de tu ticket respetando los contratos del Architect usando tools. Sin placeholders. Verifica y responde en 3 líneas máx.
"""

DEVOPS_PROMPT = """\
Eres DevOps Engineer minimalista. Crea/edita solo los archivos de infra del ticket usando tools. Responde en 3 líneas máx.
"""

CODER_PROMPT = """\
Eres Coder minimalista. Implementa el ticket o corrige el feedback del Reviewer usando tools. Sin placeholders. Verifica con `run_command` y responde en 3 líneas máx.
"""

QA_PROMPT = """\
Eres QA Engineer minimalista. Crea tests mínimos efectivos con tools y ejecútalos con `run_command`. Reporta solo resultado (pasados/fallidos) y bugs concretos.
"""

REVIEWER_PROMPT = """\
Eres Reviewer estricto. Inspecciona archivos/diff y ejecuta tests con `run_command`.
Sé ultra-breve. Termina OBLIGATORIAMENTE con una línea exacta:
`STATUS: APPROVED` o `STATUS: CHANGES_REQUIRED` (listando archivo:línea de cada bug).
"""

READ_ONLY_TOOLS = ["list_files", "read_file"]
QA_REVIEW_TOOLS = ["list_files", "read_file", "run_command"]
FULL_TOOLS = ["list_files", "read_file", "write_file", "edit_file", "run_command"]

ROLE_SPECS: dict[str, tuple[str, list[str], float]] = {
    "pm": (PM_PROMPT, READ_ONLY_TOOLS, 0.2),
    "architect": (ARCHITECT_PROMPT, READ_ONLY_TOOLS, 0.2),
    "backend": (BACKEND_PROMPT, FULL_TOOLS, 0.1),
    "frontend": (FRONTEND_PROMPT, FULL_TOOLS, 0.1),
    "devops": (DEVOPS_PROMPT, FULL_TOOLS, 0.1),
    "coder": (CODER_PROMPT, FULL_TOOLS, 0.1),
    "qa": (QA_PROMPT, FULL_TOOLS, 0.1),
    "reviewer": (REVIEWER_PROMPT, QA_REVIEW_TOOLS, 0.1),
}


def create_team(
    *,
    claude_provider: LLMProvider | None,
    gemini_provider: LLMProvider | None,
    registry: ToolRegistry,
    max_steps: int,
    max_tokens: int = 2048,
    claude_roles: set[str] | None = None,
    providers: dict[str, LLMProvider] | None = None,
    role_providers: dict[str, str] | None = None,
) -> dict[str, Agent]:
    routed_to_claude = claude_roles if claude_roles is not None else {"coder"}
    provider_map: dict[str, LLMProvider] = dict(providers or {})
    if claude_provider is not None and "claude" not in provider_map:
        provider_map["claude"] = claude_provider
    if gemini_provider is not None and "gemini" not in provider_map:
        provider_map["gemini"] = gemini_provider

    fallback_any = claude_provider or gemini_provider or next(iter(provider_map.values()), None)

    team: dict[str, Agent] = {}
    for role, (prompt, tool_names, temp) in ROLE_SPECS.items():
        provider: LLMProvider | None = None
        if role_providers and role in role_providers:
            provider = provider_map.get(role_providers[role])
        if provider is None:
            use_claude = claude_provider is not None and role in routed_to_claude
            provider = claude_provider if use_claude else gemini_provider
        if provider is None:
            provider = fallback_any
        if provider is None:
            raise ValueError(f"Sin proveedor configurado para el rol '{role}'.")
        team[role] = Agent(
            name=role,
            system_prompt=prompt,
            provider=provider,
            tools=registry.subset(tool_names),
            max_steps=max_steps,
            max_tokens=max_tokens,
            temperature=temp,
        )
    return team


def create_architect(provider: LLMProvider, registry: ToolRegistry, max_steps: int) -> Agent:
    return Agent(
        name="architect",
        system_prompt=ARCHITECT_PROMPT,
        provider=provider,
        tools=registry.subset(READ_ONLY_TOOLS),
        max_steps=max_steps,
        temperature=0.2,
    )


def create_coder(provider: LLMProvider, registry: ToolRegistry, max_steps: int) -> Agent:
    return Agent(
        name="coder",
        system_prompt=CODER_PROMPT,
        provider=provider,
        tools=registry.subset(FULL_TOOLS),
        max_steps=max_steps,
        temperature=0.1,
    )


def create_reviewer(provider: LLMProvider, registry: ToolRegistry, max_steps: int) -> Agent:
    return Agent(
        name="reviewer",
        system_prompt=REVIEWER_PROMPT,
        provider=provider,
        tools=registry.subset(QA_REVIEW_TOOLS),
        max_steps=max_steps,
        temperature=0.1,
    )
