from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

ALL_ROLES = {"pm", "architect", "backend", "frontend", "devops", "coder", "qa", "reviewer"}
ProviderMode = Literal["cli", "api"]


def parse_roles(raw: str) -> set[str]:
    cleaned = raw.strip().lower()
    if not cleaned or cleaned in {"none", "off", "0", "false"}:
        return set()
    if cleaned in {"all", "*", "todos"}:
        return set(ALL_ROLES)
    return {r.strip() for r in cleaned.split(",") if r.strip() in ALL_ROLES}


def _parse_mode(raw: str, default: ProviderMode) -> ProviderMode:
    val = raw.strip().lower()
    if val in {"cli", "api"}:
        return val  # type: ignore[return-value]
    return default


@dataclass(slots=True)
class Settings:
    anthropic_api_key: str
    gemini_api_key: str
    claude_model: str
    gemini_model: str
    workspace: Path
    claude_mode: ProviderMode = "cli"
    gemini_mode: ProviderMode = "api"
    claude_cli_model: str = ""
    gemini_cli_model: str = ""
    cli_timeout: int = 300
    claude_roles: set[str] = field(default_factory=lambda: set(ALL_ROLES))
    claude_fallback_to_gemini: bool = True
    max_tokens: int = 2048
    max_review_loops: int = 2
    max_agent_steps: int = 8
    command_timeout: int = 60
    tool_max_chars: int = 4000
    max_parallel: int = 3
    enable_git: bool = True
    auto_approve: bool = False

    @property
    def needs_gemini(self) -> bool:
        return bool(ALL_ROLES - self.claude_roles)

    @property
    def gemini_configured(self) -> bool:
        if self.gemini_mode == "cli":
            return shutil.which("gemini") is not None or shutil.which("gemini.cmd") is not None
        return bool(self.gemini_api_key)

    @property
    def provider_mode(self) -> str:
        if not self.needs_gemini:
            return "claude-only"
        if not self.claude_roles:
            return "gemini-only"
        if self.claude_mode == self.gemini_mode:
            return self.claude_mode
        return "hybrid"

    @classmethod
    def load(cls, workspace: str | Path | None = None) -> Settings:
        load_dotenv()
        ws = Path(workspace) if workspace else Path.cwd() / "workspace"
        legacy = os.getenv("MAS_PROVIDER_MODE", "").strip().lower()
        default_claude: ProviderMode = "api" if legacy == "api" else "cli"
        default_gemini: ProviderMode = "cli" if legacy == "cli" else "api"

        return cls(
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            claude_model=os.getenv("CLAUDE_MODEL", "claude-haiku-4-5").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            workspace=ws.resolve(),
            claude_mode=_parse_mode(os.getenv("MAS_CLAUDE_MODE", ""), default_claude),
            gemini_mode=_parse_mode(os.getenv("MAS_GEMINI_MODE", ""), default_gemini),
            claude_cli_model=os.getenv("CLAUDE_CLI_MODEL", "").strip(),
            gemini_cli_model=os.getenv("GEMINI_CLI_MODEL", "").strip(),
            cli_timeout=int(os.getenv("MAS_CLI_TIMEOUT", "300")),
            claude_roles=parse_roles(os.getenv("MAS_CLAUDE_ROLES", "all")),
            claude_fallback_to_gemini=os.getenv("MAS_CLAUDE_FALLBACK_TO_GEMINI", "true").lower()
            in {"1", "true", "yes"},
            max_tokens=int(os.getenv("MAS_MAX_TOKENS", "2048")),
            max_review_loops=int(os.getenv("MAS_MAX_REVIEW_LOOPS", "2")),
            max_agent_steps=int(os.getenv("MAS_MAX_AGENT_STEPS", "8")),
            command_timeout=int(os.getenv("MAS_COMMAND_TIMEOUT", "60")),
            tool_max_chars=int(os.getenv("MAS_TOOL_MAX_CHARS", "4000")),
            max_parallel=int(os.getenv("MAS_MAX_PARALLEL", "3")),
            enable_git=os.getenv("MAS_ENABLE_GIT", "true").lower() in {"1", "true", "yes"},
            auto_approve=os.getenv("MAS_AUTO_APPROVE", "false").lower() in {"1", "true", "yes"},
        )

    def validate_keys(self) -> list[str]:
        missing: list[str] = []
        if self.needs_gemini:
            if self.gemini_mode == "cli":
                if shutil.which("gemini") is None and shutil.which("gemini.cmd") is None:
                    missing.append("gemini CLI")
            elif not self.gemini_api_key:
                missing.append("GEMINI_API_KEY")

        if self.claude_roles:
            if self.claude_mode == "cli":
                if shutil.which("claude") is None and shutil.which("claude.cmd") is None:
                    missing.append("claude CLI (https://claude.ai/code)")
            elif not self.anthropic_api_key and not (self.claude_fallback_to_gemini and self.gemini_configured):
                missing.append("ANTHROPIC_API_KEY")
        return missing
