from __future__ import annotations

from typing import Protocol


class LLMError(RuntimeError):
    """Raised when the LLM provider is misconfigured or a call fails."""


class LLMClient(Protocol):
    def complete(self, system: str, messages: list[dict], max_tokens: int = 2500) -> str: ...
