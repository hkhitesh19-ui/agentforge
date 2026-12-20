import pytest

from agentforge_engine.llm.anthropic import (
    parse_anthropic_response,
    to_anthropic_messages,
    to_anthropic_tools,
)
from agentforge_engine.llm.base import ChatMessage, LlmError, ToolCall, ToolSpec


def test_system_prompt_is_hoisted_out_of_messages() -> None:
    messages = [
        ChatMessage(role="system", content="Be brief."),
        ChatMessage(role="user", content="Hello"),
    ]

    system, converted = to_anthropic_messages(messages)

    assert system == "Be brief."
    assert converted == [{"role": "user", "content": [{"type": "text", "text": "Hello"}]}]


def test_assistant_tool_calls_become_tool_use_blocks() -> None:
    call = ToolCall(id="toolu_1", name="demo.order_status", arguments={"order_id": "1001"})
    messages = [
        ChatMessage(role="user", content="Where is 1001?"),
        ChatMessage(role="assistant", content=None, tool_calls=(call,)),
    ]

    _, converted = to_anthropic_messages(messages)

    assert converted[1]["role"] == "assistant"
    assert converted[1]["content"] == [
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": "demo.order_status",
            "input": {"order_id": "1001"},
        }
    ]


def test_consecutive_tool_results_merge_into_one_user_message() -> None:
    messages = [
        ChatMessage(role="tool", content="one", tool_call_id="toolu_1"),
        ChatMessage(role="tool", content="two", tool_call_id="toolu_2"),
    ]

    _, converted = to_anthropic_messages(messages)

    assert len(converted) == 1
    assert converted[0]["role"] == "user"
    assert converted[0]["content"] == [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "one"},
        {"type": "tool_result", "tool_use_id": "toolu_2", "content": "two"},
    ]


def test_tool_specs_use_input_schema() -> None:
    spec = ToolSpec(name="t", description="d", parameters={"type": "object"})

    assert to_anthropic_tools([spec]) == [
        {"name": "t", "description": "d", "input_schema": {"type": "object"}}
    ]


def test_parses_text_and_tool_use_blocks() -> None:
    payload = {
        "model": "claude-test",
        "content": [
            {"type": "text", "text": "Checking."},
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "demo.order_status",
                "input": {"order_id": "1001"},
            },
        ],
        "usage": {"input_tokens": 20, "output_tokens": 7},
    }

    response = parse_anthropic_response(payload, fallback_model="fallback")

    assert response.content == "Checking."
    assert response.tool_calls[0].name == "demo.order_status"
    assert response.usage is not None
    assert response.usage.total_tokens == 27
    assert response.provider == "anthropic"


def test_rejects_malformed_content() -> None:
    with pytest.raises(LlmError):
        parse_anthropic_response({"content": "not a list"}, fallback_model="fallback")
