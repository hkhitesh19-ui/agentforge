import pytest

from agentforge_engine.llm.base import ChatMessage, LlmError, LlmResponse, TokenUsage, ToolCall
from agentforge_engine.llm.mock import (
    MockLlm,
    MockScriptExhausted,
    text_response,
    tool_call_response,
)


async def test_replays_script_in_order_and_records_calls() -> None:
    adapter = MockLlm([text_response("first"), text_response("second")])

    first = await adapter.complete([ChatMessage(role="user", content="hi")])
    second = await adapter.complete([ChatMessage(role="user", content="again")])

    assert first.content == "first"
    assert second.content == "second"
    assert len(adapter.calls) == 2
    assert adapter.calls[0][0].content == "hi"


async def test_exhausted_script_fails_loudly() -> None:
    adapter = MockLlm([])

    with pytest.raises(MockScriptExhausted) as error:
        await adapter.complete([ChatMessage(role="user", content="hi")])

    assert error.value.code == "MOCK_SCRIPT_EXHAUSTED"


async def test_never_invents_token_usage() -> None:
    adapter = MockLlm([text_response("hi")])

    response = await adapter.complete([ChatMessage(role="user", content="hi")])

    assert response.usage is None
    assert response.provider == "mock"


async def test_can_emit_tool_calls_deterministically() -> None:
    call = ToolCall(id="call-1", name="demo.order_status", arguments={"order_id": "1001"})
    adapter = MockLlm([tool_call_response([call])])

    response = await adapter.complete([ChatMessage(role="user", content="where is 1001?")])

    assert response.tool_calls == (call,)


def test_tool_messages_require_a_call_id() -> None:
    with pytest.raises(ValueError):
        ChatMessage(role="tool", content="result")


def test_usage_helper_builds_totals() -> None:
    usage = TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
    response = LlmResponse(content="x", usage=usage)

    assert response.usage is not None
    assert response.usage.total_tokens == 15


def test_llm_error_carries_a_code() -> None:
    error = LlmError("boom", code="LLM_HTTP_ERROR")

    assert error.code == "LLM_HTTP_ERROR"
