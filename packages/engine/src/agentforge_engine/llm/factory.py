"""Build an adapter from a provider name.

API keys are read from the environment at call time. They are never stored in
settings objects, logged, or returned to the browser.
"""

from __future__ import annotations

import os
from typing import Literal

from agentforge_engine.llm.anthropic import AnthropicAdapter
from agentforge_engine.llm.base import LlmAdapter, LlmError, LlmResponse
from agentforge_engine.llm.mock import MockLlm
from agentforge_engine.llm.openai import DEFAULT_BASE_URL, OpenAiAdapter

ProviderName = Literal["mock", "openai", "anthropic"]

PROVIDERS: tuple[str, ...] = ("mock", "openai", "anthropic")


class ProviderNotConfigured(LlmError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="PROVIDER_NOT_CONFIGURED")


def create_adapter(provider: str, *, model: str | None = None) -> LlmAdapter:
    if provider == "mock":
        return MockLlm(
            model=model or "mock-llm",
            default_response=LlmResponse(
                content="mock response",
                usage=None,
            ),
        )

    if provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise ProviderNotConfigured("OPENAI_API_KEY is not set for the openai provider.")
        if not model:
            raise ProviderNotConfigured("A model name is required for the openai provider.")
        base_url = os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
        return OpenAiAdapter(api_key=api_key, model=model, url=base_url)

    if provider == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ProviderNotConfigured("ANTHROPIC_API_KEY is not set for the anthropic provider.")
        if not model:
            raise ProviderNotConfigured("A model name is required for the anthropic provider.")
        return AnthropicAdapter(api_key=api_key, model=model)

    raise ProviderNotConfigured(f"Unknown provider: {provider!r}")
