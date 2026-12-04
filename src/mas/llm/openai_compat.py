from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from mas.llm.base import LLMProvider
from mas.types import LLMResponse, Message, ToolCall, Usage

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def is_local_endpoint(base_url: str) -> bool:
    parsed = urllib.parse.urlparse(base_url)
    return (parsed.hostname or "").lower() in LOCAL_HOSTS


class OpenAICompatibleProvider(LLMProvider):
    """Universal OpenAI-compatible Chat Completions provider.

    Works with OpenAI, OpenRouter, DeepSeek, Groq, Mistral, Together, Ollama, LM Studio, and vLLM.
    Uses Python stdlib (urllib) so zero extra dependencies are required.
    """

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str = "",
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout: int = 120,
        extra_headers: dict[str, str] | None = None,
        provider_name: str = "openai",
    ) -> None:
        self.base_url = base_url.strip().rstrip("/") or "https://api.openai.com/v1"
        if not api_key and not is_local_endpoint(self.base_url):
            raise ValueError(f"API key requerido para OpenAICompatibleProvider ({self.base_url}).")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.extra_headers = dict(extra_headers or {})
        self.name = provider_name

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    @staticmethod
    def _to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        if system:
            payload.append({"role": "system", "content": system})
        for msg in messages:
            if msg.role == "user":
                payload.append({"role": "user", "content": msg.text})
            elif msg.role == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": msg.text or None}
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                payload.append(entry)
            elif msg.role == "tool":
                for tr in msg.tool_results:
                    payload.append(
                        {
                            "role": "tool",
                            "tool_call_id": tr.tool_call_id,
                            "content": tr.content,
                        }
                    )
        return payload

    @staticmethod
    def _to_openai_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        if not tools:
            return []
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                },
            }
            for t in tools
        ]

    @staticmethod
    def _parse_response(data: dict[str, Any]) -> LLMResponse:
        choices = data.get("choices") or []
        if not choices:
            return LLMResponse(text="", tool_calls=[], usage=Usage(), raw=data)

        msg = (choices[0] or {}).get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            text = "\n".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("text")
            ).strip()
        else:
            text = str(content or "").strip()

        tool_calls: list[ToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = (tc or {}).get("function") or {}
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, dict):
                args = raw_args
            else:
                try:
                    parsed = json.loads(str(raw_args) or "{}")
                    args = parsed if isinstance(parsed, dict) else {"raw": parsed}
                except json.JSONDecodeError:
                    args = {"raw": str(raw_args)}
            tool_calls.append(
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )

        u = data.get("usage") or {}
        usage = Usage(
            input_tokens=int(u.get("prompt_tokens", 0) or u.get("input_tokens", 0) or 0),
            output_tokens=int(u.get("completion_tokens", 0) or u.get("output_tokens", 0) or 0),
        )
        return LLMResponse(text=text, tool_calls=tool_calls, usage=usage, raw=data)

    def _post_json(self, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:600]
            raise RuntimeError(f"OpenAI-compatible HTTP {exc.code} ({self.endpoint}): {err_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"OpenAI-compatible connection error ({self.endpoint}): {exc.reason}") from exc

        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise RuntimeError(f"Respuesta JSON inesperada de {self.endpoint}")
        return parsed

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_openai_messages(system, messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        oa_tools = self._to_openai_tools(tools)
        if oa_tools:
            body["tools"] = oa_tools
            body["tool_choice"] = "auto"

        data = self._post_json(body)
        return self._parse_response(data)
