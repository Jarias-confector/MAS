from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from mas.config import Settings, parse_roles
from mas.web.session import HarnessSession

STATIC_DIR = Path(__file__).resolve().parent / "static"


class RunRequest(BaseModel):
    task: str
    role: str | None = None


class ApproveRequest(BaseModel):
    action: str  # approve | revise | cancel
    feedback: str = ""


class ConfigRequest(BaseModel):
    workspace: str | None = None
    provider_mode: str | None = None
    claude_model: str | None = None
    gemini_model: str | None = None
    claude_roles: str | None = None
    enable_git: bool | None = None
    auto_approve: bool | None = None
    max_parallel: int | None = None


class DecisionRequest(BaseModel):
    text: str


def create_app(session: HarnessSession) -> FastAPI:
    app = FastAPI(title="MAS AI Harness UI", version="0.1.0")
    app.state.session = session

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(html)

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        return session.snapshot()

    @app.post("/api/config")
    def update_config(req: ConfigRequest) -> dict[str, Any]:
        try:
            return session.update_config(
                workspace=req.workspace,
                provider_mode=req.provider_mode,
                claude_model=req.claude_model,
                gemini_model=req.gemini_model,
                claude_roles=req.claude_roles,
                enable_git=req.enable_git,
                auto_approve=req.auto_approve,
                max_parallel=req.max_parallel,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/run")
    def start_run(req: RunRequest) -> dict[str, str]:
        try:
            session.start_run(req.task, role=req.role)
            return {"status": "started"}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/approve")
    def approve_plan(req: ApproveRequest) -> dict[str, str]:
        try:
            session.submit_approval(req.action, feedback=req.feedback)
            return {"status": "ok"}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/decisions")
    def add_decision(req: DecisionRequest) -> dict[str, Any]:
        try:
            return session.add_decision(req.text)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/file")
    def read_file(path: str = Query(..., min_length=1)) -> dict[str, str]:
        try:
            content = session.read_workspace_file(path)
            return {"path": path, "content": content}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/events")
    async def stream_events() -> StreamingResponse:
        loop = asyncio.get_running_loop()
        queue = session.subscribe(loop)

        async def generator():
            try:
                yield f"data: {json.dumps({'type': 'connected', 'payload': {}})}\n\n"
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=20.0)
                        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                session.unsubscribe(queue)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mas-ui", description="Web UI para MAS AI Harness (Claude + Gemini)")
    parser.add_argument("-w", "--workspace", help="Directorio destino del proyecto")
    parser.add_argument("--mode", choices=["claude-only", "hybrid", "cli", "api"], help="claude-only (100%% Claude CLI), hybrid, cli, o api")
    parser.add_argument("--host", default="127.0.0.1", help="Host de escucha (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Puerto HTTP (default: 8765)")
    parser.add_argument("-y", "--yes", action="store_true", help="Auto-aprobar plan sin pausa HITL")
    parser.add_argument("--no-git", action="store_true", help="Desactivar Git automático")
    args = parser.parse_args(argv)

    settings = Settings.load(workspace=args.workspace)
    if args.mode == "claude-only":
        settings.claude_mode = "cli"
        settings.claude_roles = parse_roles("all")
    elif args.mode == "hybrid":
        settings.claude_mode = "cli"
        settings.gemini_mode = "api"
    elif args.mode in {"cli", "api"}:
        settings.claude_mode = args.mode
        settings.gemini_mode = args.mode
    if args.yes:
        settings.auto_approve = True
    if args.no_git:
        settings.enable_git = False

    missing = settings.validate_keys()
    if missing:
        print(f"Faltan requisitos para modo {settings.provider_mode}: {', '.join(missing)}", file=sys.stderr)
        return 1

    session = HarnessSession(settings=settings)
    app = create_app(session)
    print(f"MAS AI Harness UI -> http://{args.host}:{args.port} (workspace={settings.workspace})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
