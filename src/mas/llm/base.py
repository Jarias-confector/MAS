from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from mas.types import LLMResponse, Message

FALLBACK_TRIGGERS = ("credit", "balance", "quota", "rate_limit", "rate limit", "429", "overloaded", "529")


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """Run one completion turn with optional tool definitions."""


class FallbackProvider(LLMProvider):
    """Wraps a primary provider (Claude) and falls back to secondary (Gemini) on quota/credit errors."""

    def __init__(self, primary: LLMProvider, fallback: LLMProvider) -> None:
        self.primary = primary
        self.fallback = fallback
        self.name = primary.name
        self.model = primary.model
        self._tripped = False

    def generate(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        if self._tripped:
            return self.fallback.generate(
                system=system,
                messages=messages,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        try:
            return self.primary.generate(
                system=system,
                messages=messages,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            msg = str(exc).lower()
            if any(token in msg for token in FALLBACK_TRIGGERS):
                self._tripped = True
                self.name = self.fallback.name
                self.model = self.fallback.model
                return self.fallback.generate(
                    system=system,
                    messages=messages,
                    tools=tools,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            raise
