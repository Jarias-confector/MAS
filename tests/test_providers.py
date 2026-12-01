from pathlib import Path

from mas.llm.base import FallbackProvider, LLMProvider
from mas.llm.claude import ClaudeProvider
from mas.llm.cli_providers import ClaudeCLIProvider, GeminiCLIProvider
from mas.llm.gemini import GeminiProvider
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


