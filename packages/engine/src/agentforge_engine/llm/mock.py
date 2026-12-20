"""Deterministic LLM for tests and CI.

The mock replays a fixed script of responses. It never reports token usage,
because inventing counts would make cost reporting dishonest downstream.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from agentforge_engine.llm.base import (
    ChatMessage,
    LlmError,
    LlmResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)


class MockScriptExhausted(LlmError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="MOCK_SCRIPT_EXHAUSTED")


class MockLlm:
    provider = "mock"

    def __init__(
        self,
        script: Sequence[LlmResponse] | None = None,
        *,
        model: str = "mock-llm",
        default_response: LlmResponse | None = None,
    ) -> None:
        self.model = model
        self._script: list[LlmResponse] = list(script or [])
        # Optional fallback so an endpoint can return a deterministic answer
        # without pre-scripting every call. Tests script explicitly instead.
        self._default_response = default_response
        self.calls: list[tuple[ChatMessage, ...]] = []

    async def stream_text(self, text: str) -> AsyncIterator[str]:
        """Yield word-sized deltas so SSE token events are deterministic."""
        for index, word in enumerate(text.split(" ")):
            yield ("" if index == 0 else " ") + word

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmResponse:
        self.calls.append(tuple(messages))
        if not self._script:
            if self._default_response is not None:
                return LlmResponse(
                    content=self._default_response.content,
                    tool_calls=self._default_response.tool_calls,
                    usage=self._default_response.usage,
                    provider=self.provider,
                    model=self.model,
                )
            raise MockScriptExhausted(
                "MockLLM has no scripted response left; script one response per LLM call."
            )
        response = self._script.pop(0)
        return LlmResponse(
            content=response.content,
            tool_calls=response.tool_calls,
            usage=response.usage,
            provider=self.provider,
            model=self.model,
        )


def text_response(text: str) -> LlmResponse:
    return LlmResponse(content=text, usage=None)


def tool_call_response(calls: Sequence[ToolCall], *, content: str | None = None) -> LlmResponse:
    return LlmResponse(content=content, tool_calls=tuple(calls), usage=None)


def usage(prompt: int, completion: int) -> TokenUsage:
    """Helper for tests that need a provider-shaped usage block."""
    return TokenUsage(
        prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion
    )
