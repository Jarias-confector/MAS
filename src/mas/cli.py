from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from mas.config import Settings, parse_roles
from mas.orchestrator import Orchestrator
from mas.types import RunSummary, Ticket, Usage

console = Console()


def _make_event_handler():
    def handle(event: str, payload: dict[str, Any]) -> None:
        if event == "phase":
            console.rule(f"[bold cyan]{payload['detail']}[/bold cyan]")
        elif event == "git":
            console.print(f"[green]⎇ git:[/green] {payload['detail']}")
        elif event == "agent_start":
            console.print(
                f"[dim]▶ {payload['agent']} ({payload['provider']}:{payload['model']})[/dim]"
            )
        elif event == "tool_call":
            args = payload.get("args", {})
            arg_preview = ", ".join(f"{k}={str(v)[:55]!r}" for k, v in args.items())
            console.print(f"  [yellow]⚙ [{payload['agent']}] {payload['tool']}[/yellow]({arg_preview})")
        elif event == "tool_result" and payload.get("is_error"):
            console.print(f"  [red]✗ [{payload['agent']}] {payload['tool']} devolvió error[/red]")
        elif event == "agent_done":
            u: Usage = payload["usage"]
            console.print(
                f"[dim]✓ {payload['agent']} ({payload['steps']} pasos | in={u.input_tokens} out={u.output_tokens})[/dim]"
            )

    return handle


def _render_tickets(tickets: list[Ticket], title: str = "Backlog de Tickets") -> None:
    table = Table(title=title, show_lines=False)
    table.add_column("ID", style="bold cyan")
    table.add_column("Owner", style="magenta")
    table.add_column("Depends")
    table.add_column("Status")
    table.add_column("Título")
    for t in tickets:
        table.add_row(t.id, t.owner, ",".join(t.depends_on) or "-", t.status, t.title)
    console.print(table)


def _interactive_approve(plan: str, tickets: list[Ticket]) -> tuple[bool, str]:
    _render_tickets(tickets, title="Plan propuesto · Tickets (PM)")
    console.print(Panel(Markdown(plan), title="Arquitectura propuesta (Architect · Gemini)", border_style="blue"))
    choice = console.input(
        "[bold yellow]¿Aprobar plan?[/bold yellow] [green][A]probar[/green] / [cyan][E]ditar[/cyan] / [red][C]ancelar[/red] (Enter=A): "
    ).strip()
    low = choice.lower()
    if low in {"", "a", "aprobar", "y", "yes", "si", "sí"}:
        return True, ""
    if low in {"c", "cancelar", "n", "no"}:
        return False, ""
    if low in {"e", "editar"}:
        feedback = console.input("[cyan]Feedback para ajustar el plan:[/cyan] ").strip()
        return False, feedback
    # Any other text treated directly as revision feedback
    return False, choice


def _render_summary(summary: RunSummary) -> None:
    if summary.cancelled:
        console.print("[yellow]Ejecución cancelada por el usuario.[/yellow]")
        return

    if summary.escalated:
        console.print(
            Panel(
                "\n".join(f"- {e}" for e in summary.gate_errors),
                title="STOP & ESCALATE · gate determinista falló (sin commit)",
                border_style="red",
            )
        )

    status_style = "green" if summary.approved else ("red" if summary.escalated else "yellow")
    status_label = "APPROVED" if summary.approved else ("ESCALATED" if summary.escalated else "MAX ITERATIONS REACHED")

    if summary.tickets:
        _render_tickets(summary.tickets, title="Tickets ejecutados")
    console.print(Panel(Markdown(summary.implementation or "(sin cambios)"), title="Implementación (Claude Team)", border_style="magenta"))
    if summary.qa_report:
        console.print(Panel(Markdown(summary.qa_report), title="QA (Claude)", border_style="cyan"))
    console.print(Panel(Markdown(summary.review), title=f"Review (Gemini · Gatekeeper) [{status_label}]", border_style=status_style))

    if summary.git_branch or summary.git_commit:
        console.print(
            f"[bold green]Git:[/bold green] branch=`{summary.git_branch or '-'}` commit=`{summary.git_commit or 'sin commit'}`"
        )

    table = Table(title="Uso de tokens", show_lines=False)
    table.add_column("Agente", style="cyan")
    table.add_column("Input", justify="right")
    table.add_column("Output", justify="right")
    for agent, usage in summary.usage_by_agent.items():
        if usage.input_tokens or usage.output_tokens:
            table.add_row(agent, str(usage.input_tokens), str(usage.output_tokens))
    console.print(table)


def _print_help(settings: Settings) -> None:
    console.print(
        Panel(
            "\n".join(
                [
                    "[bold]AI Harness · Equipo de Software (Claude + Gemini)[/bold]",
                    "  <tarea>                Pipeline completo: PM → Architect → [Aprobación] → Waves paralelas → QA → Reviewer → Git",
                    "  @<rol> <prompt>        Invoca rol directo: @pm @architect @backend @frontend @devops @coder @qa @reviewer",
                    "  /team                  Lista roles y modelos asignados",
                    "  /backlog               Muestra backlog persistido en .mas/backlog.json",
                    "  /memory                Muestra memoria del proyecto (.mas/project.json)",
                    "  /decide <texto>        Guarda decisión arquitectónica en .mas/",
                    "  /git                   Estado git actual del workspace",
                    "  /workspace <ruta>      Cambia directorio objetivo",
                    "  /auto                  Alterna auto-aprobación (HITL on/off)",
                    "  /exit                  Salir",
                ]
            ),
            title=f"MAS Harness · workspace={settings.workspace} · git={'on' if settings.enable_git else 'off'} · hitl={'off' if settings.auto_approve else 'on'}",
            border_style="cyan",
        )
    )


def _interactive_loop(settings: Settings) -> int:
    orch = Orchestrator(settings=settings)
    on_event = _make_event_handler()
    _print_help(settings)

    while True:
        try:
            raw = console.input("\n[bold green]harness>[/bold green] ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\nSaliendo.")
            return 0

        if not raw:
            continue
        if raw in {"/exit", "/quit"}:
            return 0
        if raw == "/help":
            _print_help(settings)
            continue
        if raw == "/team":
            table = Table(title="Equipo activo")
            table.add_column("Rol", style="cyan")
            table.add_column("Provider")
            table.add_column("Modelo")
            for name, agent in orch.team.items():
                table.add_row(name, agent.provider.name, agent.provider.model)
            console.print(table)
            continue
        if raw == "/backlog":
            tickets = orch.memory.load_backlog()
            if tickets:
                _render_tickets(tickets)
            else:
                console.print("[dim](sin backlog guardado)[/dim]")
            continue
        if raw == "/memory":
            console.print(Panel(orch.memory.render_context(), title=".mas/ Memoria del Proyecto"))
            continue
        if raw.startswith("/decide "):
            dec = raw.split(" ", 1)[1].strip()
            if dec:
                orch.memory.add_decision(dec)
                console.print("[green]Decisión guardada en .mas/project.json[/green]")
            continue
        if raw == "/git":
            branch = orch.git.current_branch() or "(sin repo git)"
            diff = orch.git.diff_summary() or "(working tree limpio)"
            console.print(Panel(f"Branch: {branch}\n\n{diff}", title="Git Status"))
            continue
        if raw == "/auto":
            settings.auto_approve = not settings.auto_approve
            console.print(f"Auto-aprobación (sin pausa HITL): [bold]{settings.auto_approve}[/bold]")
            continue
        if raw.startswith("/workspace "):
            new_ws = Path(raw.split(" ", 1)[1].strip()).resolve()
            settings.workspace = new_ws
            orch = Orchestrator(settings=settings)
            console.print(f"Workspace activo: [bold]{settings.workspace}[/bold]")
            continue

        try:
            if raw.startswith("@"):
                parts = raw.split(" ", 1)
                if len(parts) < 2 or not parts[1].strip():
                    console.print("[red]Uso: @<rol> <prompt>[/red]")
                    continue
                res = orch.run_single(parts[0], parts[1].strip(), on_event=on_event)
                console.print(Panel(Markdown(res.output), title=f"{res.agent_name} ({res.model})"))
            else:
                approve_cb = None if settings.auto_approve else _interactive_approve
                summary = orch.run_pipeline(raw, on_event=on_event, approve_fn=approve_cb)
                _render_summary(summary)
        except Exception as exc:
            console.print(f"[bold red]Error:[/bold red] {exc}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mas",
        description="AI Harness multiagente (Claude + Gemini) para equipo de software",
    )
    parser.add_argument("task", nargs="?", help="Tarea única (modo no interactivo)")
    parser.add_argument("-w", "--workspace", help="Directorio destino del proyecto")
    parser.add_argument("--mode", choices=["claude-only", "hybrid", "cli", "api"], help="claude-only (100%% Claude CLI), hybrid (Claude CLI + Gemini API), cli, o api")
    parser.add_argument("--claude-model", help="Sobrescribe CLAUDE_MODEL")
    parser.add_argument("--gemini-model", help="Sobrescribe GEMINI_MODEL")
    parser.add_argument("--claude-roles", help="Roles asignados a Claude (ej: 'all', 'backend,coder' o 'none')")
    parser.add_argument("--claude-only", action="store_true", help="Usa solo Claude CLI en los 8 roles (sin Gemini)")
    parser.add_argument("--gemini-only", action="store_true", help="Usa solo Gemini en todos los roles (0 tokens Claude)")
    parser.add_argument("--max-loops", type=int, help="Máximo de ciclos Reviewer↔Coder")
    parser.add_argument("--max-parallel", type=int, help="Máximo de agentes en paralelo por ola")
    parser.add_argument("-y", "--yes", action="store_true", help="Auto-aprobar plan sin pausa humana (HITL off)")
    parser.add_argument("--no-git", action="store_true", help="Desactivar ramas y commits automáticos de Git")
    args = parser.parse_args(argv)

    settings = Settings.load(workspace=args.workspace)
    if args.mode == "claude-only":
        settings.claude_mode = "cli"
        settings.claude_roles = parse_roles("all")
    elif args.mode == "hybrid":
        settings.claude_mode = "cli"
        settings.gemini_mode = "api"
        if not settings.needs_gemini:
            settings.claude_roles = parse_roles("backend,coder")
    elif args.mode in {"cli", "api"}:
        settings.claude_mode = args.mode
        settings.gemini_mode = args.mode
    if args.claude_model:
        settings.claude_model = args.claude_model
    if args.gemini_model:
        settings.gemini_model = args.gemini_model
    if args.claude_roles is not None:
        settings.claude_roles = parse_roles(args.claude_roles)
    if args.claude_only:
        settings.claude_mode = "cli"
        settings.claude_roles = parse_roles("all")
    if args.gemini_only:
        settings.claude_roles = set()
    if args.max_loops:
        settings.max_review_loops = args.max_loops
    if args.max_parallel:
        settings.max_parallel = args.max_parallel
    if args.yes:
        settings.auto_approve = True
    if args.no_git:
        settings.enable_git = False

    missing = settings.validate_keys()
    if missing:
        console.print(
            f"[bold red]Faltan variables de entorno:[/bold red] {', '.join(missing)}. "
            "Copia `.env.example` a `.env` y define tus API keys."
        )
        return 1

    if args.task:
        orch = Orchestrator(settings=settings)
        approve_cb = None if settings.auto_approve else _interactive_approve
        summary = orch.run_pipeline(args.task, on_event=_make_event_handler(), approve_fn=approve_cb)
        _render_summary(summary)
        if summary.cancelled:
            return 130
        return 0 if summary.approved else 2

    return _interactive_loop(settings)


if __name__ == "__main__":
    sys.exit(main())
