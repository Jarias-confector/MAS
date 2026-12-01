from __future__ import annotations

from typing import Any

from google import genai
from google.genai import types

from mas.llm.base import LLMProvider
from mas.types import LLMResponse, Message, ToolCall, Usage


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY requerido para GeminiProvider.")
        self.model = model
        self._client = genai.Client(api_key=api_key)

    @staticmethod
    def _to_gemini_contents(messages: list[Message]) -> list[types.Content]:
        contents: list[types.Content] = []
        for msg in messages:
            if msg.role == "user":
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=msg.text)],
                    )
                )
            elif msg.role == "assistant":
                # Preserve original Content object (keeps thought signatures intact).
                if isinstance(msg.raw, types.Content):
                    contents.append(msg.raw)
                    continue
                parts: list[types.Part] = []
                if msg.text:
                    parts.append(types.Part.from_text(text=msg.text))
                for tc in msg.tool_calls:
                    parts.append(
                        types.Part.from_function_call(name=tc.name, args=tc.arguments)
                    )
                contents.append(types.Content(role="model", parts=parts or [types.Part.from_text(text="")]))
            elif msg.role == "tool":
                parts = [
                    types.Part.from_function_response(
                        name=tr.name,
                        response={"result": tr.content, "is_error": tr.is_error},
                    )
                    for tr in msg.tool_results
                ]
                contents.append(types.Content(role="user", parts=parts))
        return contents

    @staticmethod
    def _to_gemini_tools(tools: list[dict[str, Any]] | None) -> list[types.Tool] | None:
        if not tools:
            return None
        declarations = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t["description"],
                parameters_json_schema=t["parameters"],
            )
            for t in tools
        ]
        return [types.Tool(function_declarations=declarations)]

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 8192,
    ) -> LLMResponse:
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            max_output_tokens=max_tokens,
            tools=self._to_gemini_tools(tools),
        )
        resp = self._client.models.generate_content(
            model=self.model,
            contents=self._to_gemini_contents(messages),
            config=config,
        )

        texts: list[str] = []
        tool_calls: list[ToolCall] = []
        raw_content: types.Content | None = None

        candidates = resp.candidates or []
        if candidates and candidates[0].content:
            raw_content = candidates[0].content
            for idx, part in enumerate(raw_content.parts or []):
                if getattr(part, "thought", False):
                    continue
                if part.text:
                    texts.append(part.text)
                if part.function_call:
                    fc = part.function_call
                    tool_calls.append(
                        ToolCall(
                            id=getattr(fc, "id", None) or f"gemini_call_{idx}_{fc.name}",
                            name=fc.name or "",
                            arguments=dict(fc.args or {}),
                        )
                    )

        meta = resp.usage_metadata
        usage = Usage(
            input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(meta, "candidates_token_count", 0) or 0,
        )
        return LLMResponse(
            text="\n".join(texts).strip(),
            tool_calls=tool_calls,
            usage=usage,
            raw=raw_content,
        )
