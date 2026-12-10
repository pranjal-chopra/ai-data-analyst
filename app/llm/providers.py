"""LLM provider adapters. Both implement LLMClient.complete()."""
from __future__ import annotations

import logging

from app.config import Settings
from app.llm.base import LLMClient, LLMError

log = logging.getLogger("llm")

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o"}


class AnthropicLLM:
    def __init__(self, api_key: str, model: str):
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=60)
        self._model = model

    def complete(self, system: str, messages: list[dict], max_tokens: int = 2500) -> str:
        import anthropic

        try:
            resp = self._client.messages.create(
                model=self._model, max_tokens=max_tokens, system=system, messages=messages, temperature=0
            )
        except anthropic.APIError as exc:
            raise LLMError(f"Anthropic API error: {exc}") from exc
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


class OpenAILLM:
    def __init__(self, api_key: str, model: str, base_url: str = ""):
        import openai

        self._client = openai.OpenAI(api_key=api_key, base_url=base_url or None, max_retries=6, timeout=60)
        self._model = model

    def complete(self, system: str, messages: list[dict], max_tokens: int = 6000) -> str:
        import openai

        try:
            resp = self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "system", "content": system}, *messages],
                max_tokens=max_tokens,
                temperature=0,
            )
        except openai.OpenAIError as exc:
            raise LLMError(f"OpenAI API error: {exc}") from exc
        return resp.choices[0].message.content or ""


def build_llm(settings: Settings) -> LLMClient:
    provider = settings.llm_provider.lower()
    model = settings.llm_model or DEFAULT_MODELS.get(provider, "")
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set. Add it to your .env file.")
        return AnthropicLLM(settings.anthropic_api_key, model)
    if provider == "openai":
        if not settings.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not set. Add it to your .env file.")
        return OpenAILLM(settings.openai_api_key, model, settings.openai_base_url)
    raise LLMError(f"Unknown LLM_PROVIDER '{settings.llm_provider}'. Use 'anthropic' or 'openai'.")
