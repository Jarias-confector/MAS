from pathlib import Path

import pytest

from mas.config import Settings, parse_role_providers
from mas.llm.base import FallbackProvider, LLMProvider
from mas.llm.claude import ClaudeProvider
from mas.llm.cli_providers import ClaudeCLIProvider, CodexCLIProvider, GeminiCLIProvider, GenericCLIProvider
from mas.llm.gemini import GeminiProvider
from mas.llm.openai_compat import OpenAICompatibleProvider, is_local_endpoint
from mas.orchestrator import Orchestrator
from mas.types import LLMResponse, Message, ToolCall, ToolResult, Usage


def test_claude_message_and_tool_conversion() -> None:
    msgs = [
        Message(role="user", text="Crea app"),
        Message(
            role="assistant",
            text="Creando archivo",
            tool_calls=[ToolCall(id="t1", name="write_file", arguments={"path": "a.py", "content": "x=1"})],
        ),
        Message(
            role="tool",
            tool_results=[ToolResult(tool_call_id="t1", name="write_file", content="OK", is_error=False)],
        ),
    ]
    converted = ClaudeProvider._to_anthropic_messages(msgs)
    assert len(converted) == 3
    assert converted[0] == {"role": "user", "content": "Crea app"}
    assert converted[1]["role"] == "assistant"
    assert converted[1]["content"][1]["type"] == "tool_use"
    assert converted[2]["role"] == "user"
    assert converted[2]["content"][0]["type"] == "tool_result"

    tools = ClaudeProvider._to_anthropic_tools(
        [{"name": "list_files", "description": "Lista", "parameters": {"type": "object", "properties": {}}}]
    )
    assert tools[0]["input_schema"]["type"] == "object"


def test_gemini_message_and_tool_conversion() -> None:
    msgs = [
        Message(role="user", text="Revisa código"),
        Message(
            role="assistant",
            text="",
            tool_calls=[ToolCall(id="g1", name="list_files", arguments={"path": "."})],
        ),
        Message(
            role="tool",
            tool_results=[ToolResult(tool_call_id="g1", name="list_files", content="app.py", is_error=False)],
        ),
    ]
    contents = GeminiProvider._to_gemini_contents(msgs)
    assert len(contents) == 3
    assert contents[0].role == "user"
    assert contents[1].role == "model"
    assert contents[1].parts[0].function_call.name == "list_files"
    assert contents[2].role == "user"
    assert contents[2].parts[0].function_response.name == "list_files"

    tools = GeminiProvider._to_gemini_tools(
        [{"name": "list_files", "description": "Lista", "parameters": {"type": "object", "properties": {}}}]
    )
    assert tools is not None
    assert tools[0].function_declarations[0].name == "list_files"


def test_fallback_provider_switches_to_gemini_on_credit_error() -> None:
    class BrokenClaude(LLMProvider):
        name = "claude"
        model = "claude-haiku-4-5"

        def generate(self, **kwargs):
            raise RuntimeError("Your credit balance is too low to access the Anthropic API.")

    class WorkingGemini(LLMProvider):
        name = "gemini"
        model = "gemini-3.5-flash-lite"

        def generate(self, **kwargs):
            return LLMResponse(text="OK from Gemini", usage=Usage(5, 5))

    fb = FallbackProvider(BrokenClaude(), WorkingGemini())
    res = fb.generate(system="test", messages=[Message(role="user", text="hi")])
    assert res.text == "OK from Gemini"
    assert fb.name == "gemini"


def test_cli_providers_strip_api_keys_and_parse_json(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-not-leak")
    monkeypatch.setenv("GEMINI_API_KEY", "aiza-should-not-leak")

    c = ClaudeCLIProvider(workspace=tmp_path)
    assert "ANTHROPIC_API_KEY" not in c._clean_env()
    text, usage = c._parse_output('{"result":"OK claude","usage":{"input_tokens":12,"output_tokens":4}}')
    assert text == "OK claude"
    assert usage.input_tokens == 12 and usage.output_tokens == 4

    g = GeminiCLIProvider(workspace=tmp_path)
    g_env = g._clean_env()
    assert "GEMINI_API_KEY" not in g_env and "GOOGLE_API_KEY" not in g_env
    g_text, g_usage = g._parse_output(
        'log line\n{"response":"OK gemini","stats":{"models":{"m":{"tokens":{"prompt":20,"candidates":7}}}}}'
    )
    assert g_text == "OK gemini"
    assert g_usage.input_tokens == 20 and g_usage.output_tokens == 7


def test_openai_compatible_provider_conversion_parsing_and_local_ollama() -> None:
    # Remote endpoint requires API key
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(api_key="", base_url="https://api.openai.com/v1", model="gpt-4o-mini")

    # Local endpoint (Ollama / LM Studio) works without API key
    ollama = OpenAICompatibleProvider(api_key="", base_url="http://localhost:11434/v1", model="qwen2.5-coder")
    assert is_local_endpoint(ollama.base_url) is True
    assert ollama.endpoint == "http://localhost:11434/v1/chat/completions"

    msgs = [
        Message(role="user", text="Crea api.py"),
        Message(
            role="assistant",
            text="Escribiendo",
            tool_calls=[ToolCall(id="call_1", name="write_file", arguments={"path": "api.py", "content": "x=1"})],
        ),
        Message(
            role="tool",
            tool_results=[ToolResult(tool_call_id="call_1", name="write_file", content="OK", is_error=False)],
        ),
    ]
    oa_msgs = OpenAICompatibleProvider._to_openai_messages("Eres Coder", msgs)
    assert oa_msgs[0] == {"role": "system", "content": "Eres Coder"}
    assert oa_msgs[2]["tool_calls"][0]["function"]["name"] == "write_file"
    assert oa_msgs[3] == {"role": "tool", "tool_call_id": "call_1", "content": "OK"}

    oa_tools = OpenAICompatibleProvider._to_openai_tools(
        [{"name": "list_files", "description": "Lista", "parameters": {"type": "object", "properties": {}}}]
    )
    assert oa_tools[0]["type"] == "function"
    assert oa_tools[0]["function"]["name"] == "list_files"

    parsed = OpenAICompatibleProvider._parse_response(
        {
            "choices": [
                {
                    "message": {
                        "content": "Listo",
                        "tool_calls": [
                            {"id": "c9", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a.py"}'}}
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 33, "completion_tokens": 11},
        }
    )
    assert parsed.text == "Listo"
    assert len(parsed.tool_calls) == 1
    assert parsed.tool_calls[0].arguments == {"path": "a.py"}
    assert parsed.usage.input_tokens == 33 and parsed.usage.output_tokens == 11


def test_codex_and_generic_cli_builders(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("mas.llm.cli_providers._resolve_binary", lambda name: f"/bin/{name}")

    codex = CodexCLIProvider(workspace=tmp_path, model="o4-mini")
    ro_cmd = codex._build_command("read_only")
    rw_cmd = codex._build_command("full")
    assert "--sandbox" in ro_cmd and "read-only" in ro_cmd
    assert "workspace-write" in rw_cmd and "-m" in rw_cmd and "o4-mini" in rw_cmd

    g_stdin = GenericCLIProvider(command_template="opencode run --model {model}", workspace=tmp_path, model="deepseek")
    cmd1, stdin1 = g_stdin._build_command("sys", "hola")
    assert cmd1 == ["/bin/opencode", "run", "--model", "deepseek"]
    assert stdin1 == "hola"

    g_arg = GenericCLIProvider(command_template="myai --prompt {prompt}", workspace=tmp_path)
    cmd2, stdin2 = g_arg._build_command("sys", "hola")
    assert cmd2 == ["/bin/myai", "--prompt", "hola"]
    assert stdin2 is None


def test_universal_role_provider_routing_and_local_validation(tmp_path: Path) -> None:
    rp = parse_role_providers("pm:openai,architect:openai,backend:codex-cli,reviewer:custom-cli,bad:nope")
    assert rp == {"pm": "openai", "architect": "openai", "backend": "codex-cli", "reviewer": "custom-cli"}

    ollama_settings = Settings(
        anthropic_api_key="",
        gemini_api_key="",
        claude_model="",
        gemini_model="",
        workspace=tmp_path,
        openai_api_key="",
        openai_base_url="http://localhost:11434/v1",
        openai_model="qwen2.5-coder",
        default_provider="openai",
        enable_git=False,
    )
    assert ollama_settings.provider_mode == "openai"
    assert ollama_settings.validate_keys() == []

    class StubProvider(LLMProvider):
        def __init__(self, name: str) -> None:
            self.name = name
            self.model = f"{name}-m"

        def generate(self, **kwargs):
            return LLMResponse(text="OK")

    p_openai = StubProvider("openai")
    p_codex = StubProvider("codex-cli")
    settings = Settings(
        anthropic_api_key="",
        gemini_api_key="",
        claude_model="",
        gemini_model="",
        workspace=tmp_path,
        default_provider="openai",
        role_providers={"backend": "codex-cli"},
        enable_git=False,
    )
    orch = Orchestrator(
        settings=settings,
        extra_providers={"openai": p_openai, "codex-cli": p_codex},
    )
    assert orch.team["pm"].provider is p_openai
    assert orch.team["backend"].provider is p_codex
    assert orch.team["reviewer"].provider is p_openai


def test_install_mas_script_copies_universal_adapters(tmp_path: Path) -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[1] / ".agents" / "skills" / "mas-harness" / "scripts" / "install_mas.py"
    spec = importlib.util.spec_from_file_location("install_mas", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    target = tmp_path / "other_project"
    target.mkdir()
    actions = mod.install(target, set(mod.VALID_ADAPTERS), force=False)
    assert actions
    assert (target / "AGENTS.md").is_file()
    assert (target / "CLAUDE.md").is_file()
    assert (target / ".claude" / "agents" / "security-reviewer.md").is_file()
    assert (target / ".cursor" / "rules" / "mas-harness.mdc").is_file()
    assert (target / ".github" / "copilot-instructions.md").is_file()
    assert (target / ".agents" / "skills" / "mas-harness" / "SKILL.md").is_file()
    assert (target / ".agents" / "skills" / "mas-harness" / "scripts" / "validate_tickets.py").is_file()
    gi = (target / ".gitignore").read_text(encoding="utf-8")
    assert ".mas/" in gi and ".env" in gi



