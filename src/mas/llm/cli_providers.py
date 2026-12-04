from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from mas.llm.base import LLMProvider
from mas.types import LLMResponse, Message, Usage


def _resolve_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        for ext in (".cmd", ".exe", ".ps1"):
            alt = shutil.which(name + ext)
            if alt:
                return alt
    raise FileNotFoundError(f"Binario '{name}' no encontrado en PATH.")


def _infer_tool_mode(tools: list[dict[str, Any]] | None) -> str:
    if not tools:
        return "none"
    names = {t.get("name", "") for t in tools}
    if "write_file" in names or "edit_file" in names:
        return "full"
    if "run_command" in names:
        return "verify"
    return "read_only"


def _format_messages(messages: list[Message]) -> str:
    chunks: list[str] = []
    for msg in messages:
        if msg.role == "user" and msg.text:
            chunks.append(msg.text)
        elif msg.role == "assistant" and msg.text:
            chunks.append(f"[Asistente previo]\n{msg.text}")
        elif msg.role == "tool" and msg.tool_results:
            for tr in msg.tool_results:
                chunks.append(f"[Tool {tr.name}]\n{tr.content}")
    return "\n\n".join(chunks).strip()


class ClaudeCLIProvider(LLMProvider):
    """Runs local Claude Code CLI (`claude -p`) using the logged-in Claude Pro/Max subscription (no USD API key)."""

    name = "claude-cli"

    def __init__(
        self,
        workspace: Path,
        model: str = "",
        timeout: int = 300,
        binary: str = "claude",
    ) -> None:
        self.workspace = workspace.resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.model = model.strip() or "default"
        self.timeout = timeout
        self._binary = binary

    def _build_command(self, system: str, tool_mode: str) -> list[str]:
        exe = _resolve_binary(self._binary)
        cmd = [
            exe,
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--system-prompt",
            system,
        ]
        if self.model and self.model != "default":
            cmd.extend(["--model", self.model])

        if tool_mode == "none":
            cmd.extend(["--tools", ""])
        elif tool_mode == "read_only":
            cmd.extend(["--tools", "Read,Glob,Grep", "--permission-mode", "plan"])
        elif tool_mode == "verify":
            cmd.extend(
                [
                    "--tools",
                    "Read,Glob,Grep,Bash",
                    "--permission-mode",
                    "acceptEdits",
                    "--allowedTools",
                    "Read,Glob,Grep,Bash",
                ]
            )
        else:
            cmd.extend(
                [
                    "--tools",
                    "default",
                    "--permission-mode",
                    "acceptEdits",
                    "--allowedTools",
                    "Read,Edit,Write,Glob,Grep,Bash",
                ]
            )
        return cmd

    def _clean_env(self) -> dict[str, str]:
        env = os.environ.copy()
        # Strip API key so Claude CLI authenticates with the user's Claude Max subscription.
        env.pop("ANTHROPIC_API_KEY", None)
        return env

    @staticmethod
    def _parse_output(stdout: str) -> tuple[str, Usage]:
        raw = stdout.strip()
        if not raw:
            return "", Usage()
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                text = str(data.get("result") or data.get("text") or "").strip()
                u = data.get("usage") or {}
                usage = Usage(
                    input_tokens=int(u.get("input_tokens", 0) or 0),
                    output_tokens=int(u.get("output_tokens", 0) or 0),
                )
                return text or raw, usage
        except json.JSONDecodeError:
            pass
        return raw, Usage()

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        tool_mode = _infer_tool_mode(tools)
        cmd = self._build_command(system, tool_mode)
        prompt = _format_messages(messages)

        proc = subprocess.run(
            cmd,
            input=prompt,
            cwd=str(self.workspace),
            env=self._clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Claude CLI error (exit {proc.returncode}): {err[:600]}")

        text, usage = self._parse_output(proc.stdout)
        return LLMResponse(text=text, tool_calls=[], usage=usage, raw=proc.stdout)


class GeminiCLIProvider(LLMProvider):
    """Runs local Gemini CLI (`gemini -p`) using the logged-in Google OAuth account (no API key billing)."""

    name = "gemini-cli"

    def __init__(
        self,
        workspace: Path,
        model: str = "",
        timeout: int = 300,
        binary: str = "gemini",
    ) -> None:
        self.workspace = workspace.resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.model = model.strip() or "default"
        self.timeout = timeout
        self._binary = binary

    def _build_command(self, tool_mode: str) -> list[str]:
        exe = _resolve_binary(self._binary)
        approval = "plan" if tool_mode in {"none", "read_only"} else "yolo"
        cmd = [
            exe,
            "--skip-trust",
            "-o",
            "json",
            "--approval-mode",
            approval,
            "-p",
            "",
        ]
        if self.model and self.model != "default":
            cmd.extend(["-m", self.model])
        return cmd

    def _clean_env(self) -> dict[str, str]:
        env = os.environ.copy()
        # Strip API keys so Gemini CLI uses the user's logged-in Google account session.
        env.pop("GEMINI_API_KEY", None)
        env.pop("GOOGLE_API_KEY", None)
        return env

    @staticmethod
    def _parse_output(stdout: str) -> tuple[str, Usage]:
        raw = stdout.strip()
        if not raw:
            return "", Usage()
        # Gemini CLI may emit log lines before the final JSON object.
        json_candidate = raw
        if not raw.startswith("{"):
            idx = raw.find("{")
            if idx != -1:
                json_candidate = raw[idx:]
        try:
            data = json.loads(json_candidate)
            if isinstance(data, dict):
                text = str(data.get("response") or data.get("result") or data.get("text") or "").strip()
                stats = data.get("stats") or {}
                models_stats = stats.get("models") or {}
                in_tok = 0
                out_tok = 0
                if isinstance(models_stats, dict):
                    for m_info in models_stats.values():
                        tokens = (m_info or {}).get("tokens") or {}
                        in_tok += int(tokens.get("prompt", 0) or tokens.get("input", 0) or 0)
                        out_tok += int(tokens.get("candidates", 0) or tokens.get("output", 0) or 0)
                return text or raw, Usage(input_tokens=in_tok, output_tokens=out_tok)
        except json.JSONDecodeError:
            pass
        return raw, Usage()

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        tool_mode = _infer_tool_mode(tools)
        cmd = self._build_command(tool_mode)
        user_body = _format_messages(messages)
        full_prompt = f"INSTRUCCIONES DEL ROL:\n{system}\n\nSOLICITUD:\n{user_body}"

        proc = subprocess.run(
            cmd,
            input=full_prompt,
            cwd=str(self.workspace),
            env=self._clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Gemini CLI error (exit {proc.returncode}): {err[:600]}")

        text, usage = self._parse_output(proc.stdout)
        return LLMResponse(text=text, tool_calls=[], usage=usage, raw=proc.stdout)


class CodexCLIProvider(LLMProvider):
    """Runs local OpenAI Codex CLI (`codex exec -`) inside the target workspace."""

    name = "codex-cli"

    def __init__(
        self,
        workspace: Path,
        model: str = "",
        timeout: int = 300,
        binary: str = "codex",
    ) -> None:
        self.workspace = workspace.resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.model = model.strip() or "default"
        self.timeout = timeout
        self._binary = binary

    def _build_command(self, tool_mode: str) -> list[str]:
        exe = _resolve_binary(self._binary)
        sandbox = "read-only" if tool_mode in {"none", "read_only"} else "workspace-write"
        cmd = [
            exe,
            "exec",
            "-C",
            str(self.workspace),
            "--sandbox",
            sandbox,
            "--skip-git-repo-check",
        ]
        if self.model and self.model != "default":
            cmd.extend(["-m", self.model])
        cmd.append("-")
        return cmd

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        tool_mode = _infer_tool_mode(tools)
        cmd = self._build_command(tool_mode)
        user_body = _format_messages(messages)
        full_prompt = f"INSTRUCCIONES DEL ROL:\n{system}\n\nSOLICITUD:\n{user_body}"

        proc = subprocess.run(
            cmd,
            input=full_prompt,
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Codex CLI error (exit {proc.returncode}): {err[:600]}")

        return LLMResponse(text=proc.stdout.strip(), tool_calls=[], usage=Usage(), raw=proc.stdout)


class GenericCLIProvider(LLMProvider):
    """Runs any custom AI CLI via command template (e.g. `opencode run`, `ollama run qwen2.5-coder`).

    Supports placeholders `{prompt}`, `{system}`, `{workspace}`, `{model}`.
    If `{prompt}` is not present in the command template, the full prompt is piped via stdin.
    """

    name = "custom-cli"

    def __init__(
        self,
        *,
        command_template: str,
        workspace: Path,
        model: str = "custom",
        timeout: int = 300,
    ) -> None:
        if not command_template.strip():
            raise ValueError("command_template requerido para GenericCLIProvider.")
        self.command_template = command_template.strip()
        self.workspace = workspace.resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.model = model.strip() or "custom"
        self.timeout = timeout

    def _build_command(self, system: str, prompt: str) -> tuple[list[str], str | None]:
        uses_prompt_arg = "{prompt}" in self.command_template
        tokens = shlex.split(self.command_template, posix=(os.name != "nt"))
        rendered: list[str] = []
        for tok in tokens:
            val = (
                tok.replace("{prompt}", prompt)
                .replace("{system}", system)
                .replace("{workspace}", str(self.workspace))
                .replace("{model}", self.model)
            )
            rendered.append(val)
        if rendered:
            rendered[0] = _resolve_binary(rendered[0])
        stdin_payload = None if uses_prompt_arg else prompt
        return rendered, stdin_payload

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        user_body = _format_messages(messages)
        full_prompt = f"INSTRUCCIONES DEL ROL:\n{system}\n\nSOLICITUD:\n{user_body}"
        cmd, stdin_payload = self._build_command(system, full_prompt)

        proc = subprocess.run(
            cmd,
            input=stdin_payload,
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Custom CLI error (exit {proc.returncode}): {err[:600]}")

        return LLMResponse(text=proc.stdout.strip(), tool_calls=[], usage=Usage(), raw=proc.stdout)
