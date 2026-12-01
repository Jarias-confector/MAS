from pathlib import Path

from mas.memory import ProjectMemory
from mas.types import RunSummary, Ticket, Usage


def test_project_memory_persists_decisions_backlog_and_runs(tmp_path: Path) -> None:
    mem = ProjectMemory(tmp_path)
    assert "(sin memoria previa" in mem.render_context()

    mem.add_decision("Usar FastAPI + SQLite")
    tickets = [
        Ticket(id="T1", title="API", description="Crear API", owner="backend", status="done"),
        Ticket(id="T2", title="UI", description="Crear UI", owner="frontend", status="pending"),
    ]
    mem.save_backlog(tickets)
    loaded_backlog = mem.load_backlog()
    assert len(loaded_backlog) == 2
    assert loaded_backlog[0].owner == "backend"
    assert loaded_backlog[1].status == "pending"

    summary = RunSummary(
        task="Crear app tareas",
        plan="Plan v1",
        implementation="Implementado",
        review="STATUS: APPROVED",
        approved=True,
        iterations=1,
        tickets=tickets,
        git_branch="mas/crear-app",
        git_commit="abc1234",
        usage_by_agent={"coder": Usage(10, 20)},
    )
    run_file = mem.record_run(summary)
    assert run_file.is_file()

    ctx = mem.render_context()
    assert "Usar FastAPI + SQLite" in ctx
    assert "Plan v1" in ctx
    assert "T1 (backend)" in ctx
    assert "APPROVED" in ctx
