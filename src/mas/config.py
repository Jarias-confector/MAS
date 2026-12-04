from __future__ import annotations

import os
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

from mas.llm.openai_compat import is_local_endpoint

ALL_ROLES = {"pm", "architect", "backend", "frontend", "devops", "coder", "qa", "reviewer"}
VALID_PROVIDERS = {"claude", "gemini", "openai", "codex-cli", "custom-cli"}
ProviderMode = Literal["cli", "api"]


def parse_roles(raw: str) -> set[str]:
    cleaned = raw.strip().lower()
    if not cleaned or cleaned in {"none", "off", "0", "false"}:
        return set()
    if cleaned in {"all", "*", "todos"}:
        return set(ALL_ROLES)
    return {r.strip() for r in cleaned.split(",") if r.strip() in ALL_ROLES}


def parse_role_providers(raw: str) -> dict[str, str]:
    """Parse `MAS_ROLE_PROVIDERS`, e.g. 'pm:gemini,backend:openai,reviewer:claude'."""
    mapping: dict[str, str] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if ":" not in pair:
            continue
        role, provider = pair.split(":", 1)
        role_k = role.strip().lower()
        prov_k = provider.strip().lower()
        if role_k in ALL_ROLES and prov_k in VALID_PROVIDERS:
            mapping[role_k] = prov_k
    return mapping


def _parse_mode(raw: str, default: ProviderMode) -> ProviderMode:
    val = raw.strip().lower()
    if val in {"cli", "api"}:
        return val  # type: ignore[return-value]
    return default


def _parse_default_provider(raw: str) -> str:
    val = raw.strip().lower()
    return val if val in VALID_PROVIDERS else ""


def _binary_exists(name: str) -> bool:
    if shutil.which(name) is not None:
        return True
    if os.name == "nt":
        return any(shutil.which(name + ext) is not None for ext in (".cmd", ".exe", ".ps1"))
    return False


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
    # Universal providers (OpenAI / OpenRouter / DeepSeek / Groq / Ollama / Codex CLI / Custom CLI)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    codex_cli_model: str = ""
    custom_cli_cmd: str = ""
    default_provider: str = ""
    role_providers: dict[str, str] = field(default_factory=dict)
    # Runtime limits
    max_tokens: int = 2048
    max_review_loops: int = 2
    max_agent_steps: int = 8
    command_timeout: int = 60
    tool_max_chars: int = 4000
    max_parallel: int = 3
    enable_git: bool = True
    auto_approve: bool = False

    def effective_role_providers(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for role in ALL_ROLES:
            if role in self.role_providers:
                mapping[role] = self.role_providers[role]
            elif self.default_provider:
                mapping[role] = self.default_provider
            else:
                mapping[role] = "claude" if role in self.claude_roles else "gemini"
        return mapping

    def required_providers(self) -> set[str]:
        return set(self.effective_role_providers().values())

    @property
    def needs_gemini(self) -> bool:
        return "gemini" in self.required_providers()

    @property
    def gemini_configured(self) -> bool:
        if self.gemini_mode == "cli":
            return _binary_exists("gemini")
        return bool(self.gemini_api_key)

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key) or is_local_endpoint(self.openai_base_url)

    @property
    def provider_mode(self) -> str:
        reqs = self.required_providers()
        if not self.default_provider and not self.role_providers:
            if not self.needs_gemini:
                return "claude-only"
            if not self.claude_roles:
                return "gemini-only"
            if self.claude_mode == self.gemini_mode:
                return self.claude_mode
            return "hybrid"
        if len(reqs) == 1:
            only = next(iter(reqs))
            if only == "claude":
                return "claude-only"
            if only == "gemini":
                return "gemini-only"
            return only
        return "multi-provider"

    @classmethod
    def load(cls, workspace: str | Path | None = None) -> Settings:
        load_dotenv()
        ws = Path(workspace) if workspace else Path.cwd() / "workspace"
        legacy = os.getenv("MAS_PROVIDER_MODE", "").strip().lower()
        default_claude: ProviderMode = "api" if legacy == "api" else "cli"
        default_gemini: ProviderMode = "cli" if legacy == "cli" else "api"

        openai_key = (os.getenv("OPENAI_API_KEY") or os.getenv("OPENROUTER_API_KEY") or "").strip()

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
            openai_api_key=openai_key,
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
            or "https://api.openai.com/v1",
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
            codex_cli_model=os.getenv("CODEX_CLI_MODEL", "").strip(),
            custom_cli_cmd=os.getenv("MAS_CUSTOM_CLI_CMD", "").strip(),
            default_provider=_parse_default_provider(os.getenv("MAS_DEFAULT_PROVIDER", "")),
            role_providers=parse_role_providers(os.getenv("MAS_ROLE_PROVIDERS", "")),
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
        reqs = self.required_providers()

        if "gemini" in reqs:
            if self.gemini_mode == "cli":
                if not _binary_exists("gemini"):
                    missing.append("gemini CLI")
            elif not self.gemini_api_key:
                missing.append("GEMINI_API_KEY")

        if "claude" in reqs:
            if self.claude_mode == "cli":
                if not _binary_exists("claude"):
                    missing.append("claude CLI (https://claude.ai/code)")
            elif not self.anthropic_api_key and not (self.claude_fallback_to_gemini and self.gemini_configured):
                missing.append("ANTHROPIC_API_KEY")

        if "openai" in reqs and not self.openai_configured:
            missing.append("OPENAI_API_KEY (o usa un endpoint local como Ollama en OPENAI_BASE_URL)")

        if "codex-cli" in reqs and not _binary_exists("codex"):
            missing.append("codex CLI (npm i -g @openai/codex)")

        if "custom-cli" in reqs:
            if not self.custom_cli_cmd:
                missing.append("MAS_CUSTOM_CLI_CMD")
            else:
                tokens = shlex.split(self.custom_cli_cmd, posix=(os.name != "nt"))
                if not tokens or not _binary_exists(tokens[0]):
                    missing.append(f"CLI binario '{tokens[0] if tokens else ''}' (MAS_CUSTOM_CLI_CMD)")

        return missing
