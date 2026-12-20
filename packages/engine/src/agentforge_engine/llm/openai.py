"""OpenAI Chat Completions adapter (function/tool calling format).

Request and response translation are pure functions so they can be tested
without a network call or an API key. `complete()` is the only part that needs
credentials, and it reads them from the caller (which gets them from env).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from agentforge_engine.llm.base import (
    ChatMessage,
    LlmError,
    LlmResponse,
    TokenUsage,
    ToolCall,
    ToolSpec,
)

DEFAULT_BASE_URL = "https://api.openai.com/v1/chat/completions"


def to_openai_messages(messages: Sequence[ChatMessage]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "tool":
            converted.append(
                {
                    "role": "tool",
                    "tool_call_id": message.tool_call_id,
                    "content": message.content or "",
                }
            )
            continue

        entry: dict[str, Any] = {"role": message.role, "content": message.content}
        if message.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments),
                    },
                }
                for call in message.tool_calls
            ]
        converted.append(entry)
    return converted


def to_openai_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


def parse_openai_response(payload: dict[str, Any], *, fallback_model: str) -> LlmResponse:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LlmError("OpenAI response contained no choices")

    first = choices[0]
    if not isinstance(first, dict):
        raise LlmError("OpenAI response choice was not an object")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LlmError("OpenAI response contained no message")

    tool_calls: list[ToolCall] = []
    raw_calls = message.get("tool_calls") or []
    if not isinstance(raw_calls, list):
        raise LlmError("OpenAI tool_calls field was not a list")

    for index, raw_call in enumerate(raw_calls):
        if not isinstance(raw_call, dict):
            raise LlmError("OpenAI tool call was not an object")
        function = raw_call.get("function")
        if not isinstance(function, dict) or not function.get("name"):
            raise LlmError("OpenAI tool call was missing a function name")
        name = str(function["name"])
        raw_arguments = function.get("arguments") or "{}"
        if not isinstance(raw_arguments, str):
            raise LlmError("OpenAI tool call arguments were not a JSON string")
        try:
            arguments = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            raise LlmError(
                f"OpenAI tool call arguments for {name} were not valid JSON",
                code="LLM_BAD_TOOL_ARGUMENTS",
            ) from exc
        if not isinstance(arguments, dict):
            raise LlmError(
                f"OpenAI tool call arguments for {name} must be a JSON object",
                code="LLM_BAD_TOOL_ARGUMENTS",
            )
        tool_calls.append(
            ToolCall(
                id=str(raw_call.get("id") or f"call_{index}"),
                name=name,
                arguments=arguments,
            )
        )

    usage_raw = payload.get("usage")
    usage: TokenUsage | None = None
    if isinstance(usage_raw, dict):
        prompt = int(usage_raw.get("prompt_tokens") or 0)
        completion = int(usage_raw.get("completion_tokens") or 0)
        total = int(usage_raw.get("total_tokens") or prompt + completion)
        usage = TokenUsage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)

    content = message.get("content")
    return LlmResponse(
        content=content if isinstance(content, str) else None,
        tool_calls=tuple(tool_calls),
        usage=usage,
        provider="openai",
        model=str(payload.get("model") or fallback_model),
    )


class OpenAiAdapter:
    provider = "openai"

    def __init__(self, *, api_key: str, model: str, url: str = DEFAULT_BASE_URL) -> None:
        if not api_key:
            raise ValueError("OpenAI adapter requires an API key")
        self.model = model
        self._api_key = api_key
        self._url = url

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmResponse:
        body: dict[str, Any] = {"model": self.model, "messages": to_openai_messages(messages)}
        if tools:
            body["tools"] = to_openai_tools(tools)
        if temperature is not None:
            body["temperature"] = temperature
        if max_tokens is not None:
            body["max_tokens"] = max_tokens

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                self._url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=body,
            )

        if response.status_code >= 400:
            # The body can echo prompts back, so only the status is surfaced.
            raise LlmError(
                f"OpenAI request failed with HTTP {response.status_code}",
                code="LLM_HTTP_ERROR",
            )

        payload = response.json()
        if not isinstance(payload, dict):
            raise LlmError("OpenAI response was not a JSON object")
        return parse_openai_response(payload, fallback_model=self.model)
