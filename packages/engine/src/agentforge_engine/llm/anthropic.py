"""Anthropic Messages API adapter (tool_use / tool_result format).

Translation is pure and unit tested; `complete()` needs credentials and is the
only code path that touches the network.
"""

from __future__ import annotations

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

DEFAULT_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


def to_anthropic_messages(
    messages: Sequence[ChatMessage],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Return (system prompt, message list) in Anthropic's shape.

    Anthropic carries the system prompt outside the message list, and groups
    consecutive tool results into one user message.
    """
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    trailing_tool_results = False

    for message in messages:
        if message.role == "system":
            if message.content:
                system_parts.append(message.content)
            continue

        if message.role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": message.tool_call_id,
                "content": message.content or "",
            }
            if trailing_tool_results and converted:
                converted[-1]["content"].append(block)
            else:
                converted.append({"role": "user", "content": [block]})
                trailing_tool_results = True
            continue

        if message.role == "assistant":
            blocks: list[dict[str, Any]] = []
            if message.content:
                blocks.append({"type": "text", "text": message.content})
            for call in message.tool_calls:
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": call.id,
                        "name": call.name,
                        "input": call.arguments,
                    }
                )
            converted.append({"role": "assistant", "content": blocks})
            trailing_tool_results = False
            continue

        converted.append(
            {"role": "user", "content": [{"type": "text", "text": message.content or ""}]}
        )
        trailing_tool_results = False

    return ("\n\n".join(system_parts) or None), converted


def to_anthropic_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.parameters,
        }
        for tool in tools
    ]


def parse_anthropic_response(payload: dict[str, Any], *, fallback_model: str) -> LlmResponse:
    content = payload.get("content")
    if not isinstance(content, list):
        raise LlmError("Anthropic response contained no content blocks")

    texts: list[str] = []
    tool_calls: list[ToolCall] = []
    for block in content:
        if not isinstance(block, dict):
            raise LlmError("Anthropic content block was not an object")
        block_type = block.get("type")
        if block_type == "text":
            texts.append(str(block.get("text") or ""))
        elif block_type == "tool_use":
            name = block.get("name")
            if not name:
                raise LlmError("Anthropic tool_use block was missing a name")
            arguments = block.get("input")
            if not isinstance(arguments, dict):
                raise LlmError(
                    f"Anthropic tool_use input for {name} must be an object",
                    code="LLM_BAD_TOOL_ARGUMENTS",
                )
            tool_calls.append(
                ToolCall(
                    id=str(block.get("id") or f"toolu_{len(tool_calls)}"),
                    name=str(name),
                    arguments=arguments,
                )
            )

    usage_raw = payload.get("usage")
    usage: TokenUsage | None = None
    if isinstance(usage_raw, dict):
        prompt = int(usage_raw.get("input_tokens") or 0)
        completion = int(usage_raw.get("output_tokens") or 0)
        usage = TokenUsage(
            prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion
        )

    text = "".join(texts)
    return LlmResponse(
        content=text or None,
        tool_calls=tuple(tool_calls),
        usage=usage,
        provider="anthropic",
        model=str(payload.get("model") or fallback_model),
    )


class AnthropicAdapter:
    provider = "anthropic"

    def __init__(self, *, api_key: str, model: str, url: str = DEFAULT_URL) -> None:
        if not api_key:
            raise ValueError("Anthropic adapter requires an API key")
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
        system, converted = to_anthropic_messages(messages)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": converted,
            "max_tokens": max_tokens or 1024,
        }
        if system:
            body["system"] = system
        if tools:
            body["tools"] = to_anthropic_tools(tools)
        if temperature is not None:
            body["temperature"] = temperature

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                self._url,
                headers={
                    "x-api-key": self._api_key,
                    "anthropic-version": ANTHROPIC_VERSION,
                },
                json=body,
            )

        if response.status_code >= 400:
            raise LlmError(
                f"Anthropic request failed with HTTP {response.status_code}",
                code="LLM_HTTP_ERROR",
            )

        payload = response.json()
        if not isinstance(payload, dict):
            raise LlmError("Anthropic response was not a JSON object")
        return parse_anthropic_response(payload, fallback_model=self.model)
