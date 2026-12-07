from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from mas.agents.base import Agent, EventCallback
from mas import gates
from mas.agents.roles import create_team
from mas.config import Settings
from mas.git_ops import GitManager
from mas.llm.base import FallbackProvider, LLMProvider
from mas.llm.claude import ClaudeProvider
from mas.llm.cli_providers import ClaudeCLIProvider, CodexCLIProvider, GeminiCLIProvider, GenericCLIProvider
from mas.llm.gemini import GeminiProvider
from mas.llm.openai_compat import OpenAICompatibleProvider
from mas.memory import ProjectMemory
from mas.tools.workspace import WorkspaceTools
from mas.types import AgentResult, RunSummary, Ticket, Usage

STATUS_APPROVED_RE = re.compile(r"^\s*STATUS:\s*APPROVED\s*$", re.IGNORECASE | re.MULTILINE)
JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\[.*?\])\s*```", re.DOTALL | re.IGNORECASE)
# PM gets this many attempts to emit tickets that pass validate_tickets.py.
MAX_PM_ATTEMPTS = 3

# Returns (approved, feedback_if_revising). (False, "") cancels the run.
ApproveCallback = Callable[[str, list[Ticket]], tuple[bool, str]]


class Orchestrator:
    """AI Harness orchestrating a multi-agent software team with memory, parallelism, HITL, and Git."""

    def __init__(
        self,
        *,
        settings: Settings,
        claude_provider: LLMProvider | None = None,
        gemini_provider: LLMProvider | None = None,
        extra_providers: dict[str, LLMProvider] | None = None,
    ) -> None:
        self.settings = settings
        self.workspace_tools = WorkspaceTools(
            settings.workspace,
            command_timeout=settings.command_timeout,
            max_output_chars=settings.tool_max_chars,
        )
        self.registry = self.workspace_tools.build_registry()
        self.memory = ProjectMemory(settings.workspace)
        self.git = GitManager(settings.workspace)

        required = settings.required_providers()
        injected = dict(extra_providers or {})

        want_gemini = ("gemini" in required) or (
            "claude" in required and settings.claude_fallback_to_gemini and settings.gemini_configured
        )
        if gemini_provider is not None:
            self.gemini: LLMProvider | None = gemini_provider
        elif "gemini" in injected:
            self.gemini = injected["gemini"]
        elif want_gemini and settings.gemini_mode == "cli":
            self.gemini = GeminiCLIProvider(
                workspace=settings.workspace,
                model=settings.gemini_cli_model,
                timeout=settings.cli_timeout,
            )
        elif want_gemini and settings.gemini_api_key:
            self.gemini = GeminiProvider(settings.gemini_api_key, settings.gemini_model)
        else:
            self.gemini = None

        if claude_provider is not None:
            resolved_claude: LLMProvider | None = claude_provider
        elif "claude" in injected:
            resolved_claude = injected["claude"]
        elif "claude" not in required:
            resolved_claude = None
        elif settings.claude_mode == "cli":
            raw_cli: LLMProvider = ClaudeCLIProvider(
                workspace=settings.workspace,
                model=settings.claude_cli_model,
                timeout=settings.cli_timeout,
            )
            resolved_claude = (
                FallbackProvider(raw_cli, self.gemini)
                if (settings.claude_fallback_to_gemini and self.gemini is not None)
                else raw_cli
            )
        elif settings.anthropic_api_key:
            raw_api: LLMProvider = ClaudeProvider(settings.anthropic_api_key, settings.claude_model)
            resolved_claude = (
                FallbackProvider(raw_api, self.gemini)
                if (settings.claude_fallback_to_gemini and self.gemini is not None)
                else raw_api
            )
        else:
            resolved_claude = None

        self.claude = resolved_claude

        self.providers: dict[str, LLMProvider] = dict(injected)
        if self.claude is not None:
            self.providers["claude"] = self.claude
        if self.gemini is not None:
            self.providers["gemini"] = self.gemini

        if "openai" in required and "openai" not in self.providers and settings.openai_configured:
            self.providers["openai"] = OpenAICompatibleProvider(
                api_key=settings.openai_api_key,
                model=settings.openai_model,
                base_url=settings.openai_base_url,
                timeout=settings.cli_timeout,
            )

        if "codex-cli" in required and "codex-cli" not in self.providers:
            self.providers["codex-cli"] = CodexCLIProvider(
                workspace=settings.workspace,
                model=settings.codex_cli_model,
                timeout=settings.cli_timeout,
            )

        if "custom-cli" in required and "custom-cli" not in self.providers and settings.custom_cli_cmd:
            self.providers["custom-cli"] = GenericCLIProvider(
                command_template=settings.custom_cli_cmd,
                workspace=settings.workspace,
                timeout=settings.cli_timeout,
            )

        use_explicit_routing = bool(settings.default_provider or settings.role_providers)
        self.team: dict[str, Agent] = create_team(
            claude_provider=self.claude,
            gemini_provider=self.gemini,
            registry=self.registry,
            max_steps=settings.max_agent_steps,
            max_tokens=settings.max_tokens,
            claude_roles=settings.claude_roles,
            providers=self.providers,
            role_providers=settings.effective_role_providers() if use_explicit_routing else None,
        )
        self._lock = threading.Lock()

    @property
    def architect(self) -> Agent:
        return self.team["architect"]

    @property
    def coder(self) -> Agent:
        return self.team["coder"]

    @property
    def reviewer(self) -> Agent:
        return self.team["reviewer"]

    def get_agent(self, name: str) -> Agent:
        key = name.lower().lstrip("@")
        if key not in self.team:
            valid = ", ".join(self.team.keys())
            raise ValueError(f"Agente desconocido '{name}'. Usa: {valid}.")
        return self.team[key]

    def run_single(self, agent_name: str, prompt: str, on_event: EventCallback | None = None) -> AgentResult:
        mem_ctx = self.memory.render_context()
        enriched = f"Contexto del proyecto (.mas/):\n{mem_ctx}\n\nSolicitud:\n{prompt}"
        return self.get_agent(agent_name).run(enriched, on_event=on_event)

    @staticmethod
    def is_approved(review_text: str) -> bool:
        return bool(STATUS_APPROVED_RE.search(review_text))

    @staticmethod
    def parse_tickets(pm_output: str, fallback_task: str) -> list[Ticket]:
        raw_json = ""
        match = JSON_BLOCK_RE.search(pm_output)
        if match:
            raw_json = match.group(1)
        else:
            start = pm_output.find("[")
            end = pm_output.rfind("]")
            if start != -1 and end > start:
                raw_json = pm_output[start : end + 1]

        if raw_json:
            try:
                parsed = json.loads(raw_json)
                if isinstance(parsed, list) and parsed:
                    tickets = [Ticket.from_dict(item) for item in parsed if isinstance(item, dict)]
                    if tickets:
                        return tickets
            except json.JSONDecodeError:
                pass

        return [
            Ticket(
                id="T1",
                title=fallback_task[:80],
                description=fallback_task,
                owner="coder",
            )
        ]

    @staticmethod
    def schedule_waves(tickets: list[Ticket]) -> list[list[Ticket]]:
        """Topological wave scheduler for parallel ticket execution."""
        by_id = {t.id: t for t in tickets}
        remaining = {t.id for t in tickets}
        completed: set[str] = set()
        waves: list[list[Ticket]] = []

        while remaining:
            ready_ids = [
                tid
                for tid in list(remaining)
                if all((dep in completed or dep not in by_id) for dep in by_id[tid].depends_on)
            ]
            if not ready_ids:
                # Cycle detected: break deterministically by running remaining tickets together.
                ready_ids = sorted(remaining)

            wave = [by_id[tid] for tid in sorted(ready_ids)]
            waves.append(wave)
            for tid in ready_ids:
                remaining.remove(tid)
                completed.add(tid)

        return waves

    def _safe_event(self, on_event: EventCallback | None) -> EventCallback | None:
        if on_event is None:
            return None

        def wrapped(event: str, payload: dict[str, Any]) -> None:
            with self._lock:
                on_event(event, payload)

        return wrapped

    def _execute_ticket(
        self,
        ticket: Ticket,
        task: str,
        plan: str,
        memory_ctx: str,
        safe_event: EventCallback | None,
    ) -> tuple[Ticket, AgentResult]:
        ticket.status = "in_progress"
        agent = self.team.get(ticket.owner, self.team["coder"])
        files_hint = ", ".join(ticket.files) if ticket.files else "(según plan del Architect)"
        prompt = (
            f"Contexto previo (.mas/):\n{memory_ctx}\n\n"
            f"Objetivo global:\n{task}\n\n"
            f"Plan y contratos del Architect:\n{plan}\n\n"
            f"Tu ticket asignado ({ticket.id} · owner={ticket.owner}):\n"
            f"- Título: {ticket.title}\n"
            f"- Archivos objetivo: {files_hint}\n"
            f"- Especificación: {ticket.description}\n\n"
            "Implementa este ticket en el workspace y verifica que funcione."
        )
        try:
            res = agent.run(prompt, on_event=safe_event)
            ticket.status = "done"
            ticket.result = res.output
            return ticket, res
        except Exception as exc:
            ticket.status = "failed"
            ticket.result = f"Error: {exc}"
            raise

    @staticmethod
    def _gate_event(safe_event: EventCallback | None, gate: str, errors: list[str]) -> None:
        if safe_event is None:
            return
        if errors:
            detail = f"GATE {gate}: FAIL\n" + "\n".join(f"  - {e}" for e in errors)
        else:
            detail = f"GATE {gate}: OK"
        safe_event("phase", {"phase": "gate", "gate": gate, "ok": not errors, "detail": detail})

    def _plan_tickets(
        self,
        base_prompt: str,
        usage_by_agent: dict[str, Usage],
        safe_event: EventCallback | None,
    ) -> tuple[list[Ticket], list[str]]:
        """Run the PM until its tickets pass validate_tickets.py (or attempts run out)."""
        errors: list[str] = []
        for attempt in range(1, MAX_PM_ATTEMPTS + 1):
            prompt = base_prompt
            if errors:
                prompt += (
                    f"\n\nTu JSON anterior (intento {attempt - 1}) falló el gate `validate_tickets.py`:\n"
                    + "\n".join(f"- {e}" for e in errors)
                    + "\nCorrígelo y responde SOLO con el bloque ```json```."
                )
            pm_res = self.team["pm"].run(prompt, on_event=safe_event)
            usage_by_agent["pm"].add(pm_res.usage)
            data = gates.extract_ticket_json(pm_res.output)
            errors, _waves = gates.validate_tickets(data)
            self._gate_event(safe_event, "validate_tickets", errors)
            if not errors:
                return [Ticket.from_dict(item) for item in data], []
        return [], errors

    def _escalate(
        self,
        *,
        task: str,
        plan: str,
        implementation: str,
        tickets: list[Ticket],
        usage_by_agent: dict[str, Usage],
        errors: list[str],
        git_branch: str = "",
        qa_report: str = "",
        review: str = "",
        iterations: int = 0,
    ) -> RunSummary:
        """STOP & ESCALATE: a deterministic gate failed, nothing is committed."""
        summary = RunSummary(
            task=task,
            plan=plan,
            implementation=implementation,
            review=review,
            approved=False,
            iterations=iterations,
            tickets=tickets,
            qa_report=qa_report,
            git_branch=git_branch,
            escalated=True,
            gate_errors=errors,
            usage_by_agent=usage_by_agent,
        )
        self.memory.record_run(summary)
        return summary

    def run_pipeline(
        self,
        task: str,
        on_event: EventCallback | None = None,
        approve_fn: ApproveCallback | None = None,
    ) -> RunSummary:
        """Execute full AI Harness lifecycle:
        Memory -> PM + Architect -> HITL Gate -> Git Branch -> Parallel Waves -> QA -> Review Loop -> Commit + Memory.
        """
        safe_event = self._safe_event(on_event)
        usage_by_agent: dict[str, Usage] = {name: Usage() for name in self.team}
        memory_ctx = self.memory.render_context()

        # 1 & 2. Planning loop with Human-in-the-loop gate
        plan_feedback = ""
        tickets: list[Ticket] = []
        plan_text = ""

        while True:
            if safe_event:
                safe_event("phase", {"phase": "pm", "detail": "PM (Gemini) generando backlog de tickets"})

            pm_prompt = (
                f"Memoria del proyecto (.mas/):\n{memory_ctx}\n\n"
                f"Requerimiento del usuario:\n{task}"
            )
            if plan_feedback:
                pm_prompt += f"\n\nAjustes solicitados por el humano sobre el plan anterior:\n{plan_feedback}"

            tickets, ticket_errors = self._plan_tickets(pm_prompt, usage_by_agent, safe_event)
            if ticket_errors:
                return self._escalate(
                    task=task,
                    plan="",
                    implementation="",
                    tickets=[],
                    usage_by_agent=usage_by_agent,
                    errors=[f"validate_tickets: {e}" for e in ticket_errors],
                )

            if safe_event:
                safe_event("phase", {"phase": "architect", "detail": "Architect (Gemini) diseñando arquitectura y contratos"})

            tickets_json = json.dumps([t.to_dict() for t in tickets], indent=2, ensure_ascii=False)
            arch_prompt = (
                f"Memoria del proyecto (.mas/):\n{memory_ctx}\n\n"
                f"Requerimiento del usuario:\n{task}\n\n"
                f"Tickets propuestos por PM:\n{tickets_json}"
            )
            if plan_feedback:
                arch_prompt += f"\n\nAjustes solicitados por el humano:\n{plan_feedback}"

            arch_res = self.team["architect"].run(arch_prompt, on_event=safe_event)
            usage_by_agent["architect"].add(arch_res.usage)
            plan_text = arch_res.output

            # 4. Human-in-the-loop approval gate
            if self.settings.auto_approve or approve_fn is None:
                break

            approved_plan, feedback = approve_fn(plan_text, tickets)
            if approved_plan:
                break
            if feedback.strip():
                plan_feedback = feedback.strip()
                self.memory.add_decision(f"Feedback humano al plan: {plan_feedback}")
                continue

            cancelled = RunSummary(
                task=task,
                plan=plan_text,
                implementation="",
                review="",
                approved=False,
                iterations=0,
                tickets=tickets,
                cancelled=True,
                usage_by_agent=usage_by_agent,
            )
            self.memory.record_run(cancelled)
            return cancelled

        # Persist approved backlog
        self.memory.save_backlog(tickets)

        # 5. Git feature branch
        git_branch = ""
        if self.settings.enable_git:
            git_branch = self.git.create_feature_branch(task)
            if git_branch and safe_event:
                safe_event("git", {"action": "branch", "detail": f"Rama creada: {git_branch}"})
            preflight_errors = gates.preflight(self.settings.workspace, require_mas_branch=bool(git_branch))
            self._gate_event(safe_event, "check_preflight", preflight_errors)
            if preflight_errors:
                return self._escalate(
                    task=task,
                    plan=plan_text,
                    implementation="",
                    tickets=tickets,
                    usage_by_agent=usage_by_agent,
                    errors=[f"check_preflight: {e}" for e in preflight_errors],
                    git_branch=git_branch,
                )

        # 3. Parallel wave execution across specialized team
        waves = self.schedule_waves(tickets)
        impl_parts: list[str] = []
        run_baseline = gates.snapshot(self.settings.workspace)

        for wave_idx, wave in enumerate(waves, start=1):
            labels = ", ".join(f"{t.id}:{t.owner}" for t in wave)
            if safe_event:
                mode = "paralelo" if len(wave) > 1 else "secuencial"
                safe_event(
                    "phase",
                    {"phase": "wave", "detail": f"Ola {wave_idx}/{len(waves)} ({mode}): {labels}"},
                )

            wave_baseline = gates.snapshot(self.settings.workspace)
            if len(wave) == 1 or self.settings.max_parallel <= 1:
                for ticket in wave:
                    t, res = self._execute_ticket(ticket, task, plan_text, memory_ctx, safe_event)
                    usage_by_agent[res.agent_name].add(res.usage)
                    impl_parts.append(f"### {t.id} · {t.title} ({t.owner})\n{res.output}")
            else:
                workers = min(len(wave), self.settings.max_parallel)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {
                        pool.submit(self._execute_ticket, t, task, plan_text, memory_ctx, safe_event): t
                        for t in wave
                    }
                    wave_results: dict[str, tuple[Ticket, AgentResult]] = {}
                    for fut in as_completed(futures):
                        t, res = fut.result()
                        with self._lock:
                            usage_by_agent[res.agent_name].add(res.usage)
                        wave_results[t.id] = (t, res)
                    for t in wave:
                        rt, res = wave_results[t.id]
                        impl_parts.append(f"### {rt.id} · {rt.title} ({rt.owner})\n{res.output}")

            self.memory.save_backlog(tickets)

            # Landing & scope gate (check_scope.py --tickets --ticket-id <wave> --check-secrets)
            wave_changed = gates.changed_since(wave_baseline, gates.snapshot(self.settings.workspace))
            allowed = {f for t in wave for f in t.files}
            scope_errors = gates.check_changes(self.settings.workspace, wave_changed, allowed=allowed)
            self._gate_event(safe_event, f"check_scope (ola {wave_idx})", scope_errors)
            if scope_errors:
                return self._escalate(
                    task=task,
                    plan=plan_text,
                    implementation="\n\n".join(impl_parts),
                    tickets=tickets,
                    usage_by_agent=usage_by_agent,
                    errors=[f"check_scope ola {wave_idx}: {e}" for e in scope_errors],
                    git_branch=git_branch,
                )

        impl_output = "\n\n".join(impl_parts)

        # QA phase (Claude writes & executes automated tests)
        if safe_event:
            safe_event("phase", {"phase": "qa", "detail": "QA (Claude) creando y ejecutando pruebas"})
        qa_prompt = (
            f"Requerimiento:\n{task}\n\n"
            f"Plan del Architect:\n{plan_text}\n\n"
            f"Implementación realizada:\n{impl_output}\n\n"
            "Escribe o actualiza tests automatizados y ejecútalos con `run_command`."
        )
        qa_res = self.team["qa"].run(qa_prompt, on_event=safe_event)
        usage_by_agent["qa"].add(qa_res.usage)
        qa_report = qa_res.output

        # Reviewer <-> Coder verification loop
        review_output = ""
        approved = False
        iterations = 0
        final_gate_errors: list[str] = []

        for iteration in range(1, self.settings.max_review_loops + 1):
            iterations = iteration
            final_gate_errors = []
            if safe_event:
                safe_event(
                    "phase",
                    {"phase": "review", "detail": f"Reviewer (Gemini) auditando iteración {iteration}"},
                )

            diff_info = self.git.diff_summary() if self.settings.enable_git else ""
            review_prompt = (
                f"Requerimiento:\n{task}\n\n"
                f"Plan del Architect:\n{plan_text}\n\n"
                f"Reporte de implementación:\n{impl_output}\n\n"
                f"Reporte de QA:\n{qa_report}\n\n"
            )
            if diff_info:
                review_prompt += f"Cambios Git:\n{diff_info}\n\n"
            review_prompt += "Inspecciona el código en el workspace, ejecuta validaciones/tests y emite tu veredicto."

            review_res = self.team["reviewer"].run(review_prompt, on_event=safe_event)
            usage_by_agent["reviewer"].add(review_res.usage)
            review_output = review_res.output

            fix_feedback = review_output
            if self.is_approved(review_output):
                # Final gate (check_scope.py --check-secrets) over everything this run touched.
                run_changed = gates.changed_since(run_baseline, gates.snapshot(self.settings.workspace))
                final_gate_errors = gates.check_changes(self.settings.workspace, run_changed)
                self._gate_event(safe_event, "check_scope final", final_gate_errors)
                if not final_gate_errors:
                    approved = True
                    break
                fix_feedback = (
                    "El Reviewer aprobó, pero el gate determinista `check_scope.py --check-secrets` FALLÓ:\n"
                    + "\n".join(f"- {e}" for e in final_gate_errors)
                    + "\nElimina secretos hardcodeados (usa variables de entorno) y revierte cambios a archivos prohibidos."
                )

            if iteration < self.settings.max_review_loops:
                if safe_event:
                    safe_event(
                        "phase",
                        {"phase": "fix", "detail": f"Coder (Claude) corrigiendo hallazgos (ronda {iteration})"},
                    )
                fix_prompt = (
                    f"Requerimiento original:\n{task}\n\n"
                    f"Plan del Architect:\n{plan_text}\n\n"
                    f"Feedback del Reviewer (iteración {iteration}):\n{fix_feedback}\n\n"
                    "Corrige todos los issues reportados y verifica que los tests pasen."
                )
                fix_res = self.team["coder"].run(fix_prompt, on_event=safe_event)
                usage_by_agent["coder"].add(fix_res.usage)
                impl_output += f"\n\n### Fix ronda {iteration} (coder)\n{fix_res.output}"

        if final_gate_errors and not approved:
            return self._escalate(
                task=task,
                plan=plan_text,
                implementation=impl_output,
                tickets=tickets,
                usage_by_agent=usage_by_agent,
                errors=[f"check_scope final: {e}" for e in final_gate_errors],
                git_branch=git_branch,
                qa_report=qa_report,
                review=review_output,
                iterations=iterations,
            )

        # Git commit on approval (all gates green)
        git_commit = ""
        if self.settings.enable_git and approved:
            short_task = task.splitlines()[0][:60].strip()
            git_commit = self.git.commit_all(f"feat(mas): {short_task}")
            if git_commit and safe_event:
                safe_event("git", {"action": "commit", "detail": f"Commit {git_commit} en {git_branch}"})

        summary = RunSummary(
            task=task,
            plan=plan_text,
            implementation=impl_output,
            review=review_output,
            approved=approved,
            iterations=iterations,
            tickets=tickets,
            qa_report=qa_report,
            git_branch=git_branch,
            git_commit=git_commit,
            usage_by_agent=usage_by_agent,
        )
        self.memory.record_run(summary)
        return summary
