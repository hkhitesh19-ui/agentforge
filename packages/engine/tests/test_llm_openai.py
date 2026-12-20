import json

import pytest

from agentforge_engine.llm.base import ChatMessage, LlmError, ToolCall, ToolSpec
from agentforge_engine.llm.openai import parse_openai_response, to_openai_messages, to_openai_tools


def test_system_user_and_assistant_messages_translate() -> None:
    messages = [
        ChatMessage(role="system", content="Be brief."),
        ChatMessage(role="user", content="Hello"),
        ChatMessage(role="assistant", content="Hi"),
    ]

    assert to_openai_messages(messages) == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi"},
    ]


def test_assistant_tool_calls_and_tool_results_translate() -> None:
    call = ToolCall(id="call-1", name="demo.order_status", arguments={"order_id": "1001"})
    messages = [
        ChatMessage(role="assistant", content=None, tool_calls=(call,)),
        ChatMessage(role="tool", content='{"found": true}', tool_call_id="call-1"),
    ]

    converted = to_openai_messages(messages)

    assert converted[0]["tool_calls"][0]["function"]["name"] == "demo.order_status"
    assert json.loads(converted[0]["tool_calls"][0]["function"]["arguments"]) == {
        "order_id": "1001"
    }
    assert converted[1] == {
        "role": "tool",
        "tool_call_id": "call-1",
        "content": '{"found": true}',
    }


def test_tool_specs_translate_to_functions() -> None:
    spec = ToolSpec(
        name="demo.order_status",
        description="Look up an order",
        parameters={"type": "object", "properties": {"order_id": {"type": "string"}}},
    )

    converted = to_openai_tools([spec])

    assert converted == [
        {
            "type": "function",
            "function": {
                "name": "demo.order_status",
                "description": "Look up an order",
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}},
            },
        }
    ]


def test_parses_text_response_and_usage() -> None:
    payload = {
        "model": "gpt-test",
        "choices": [{"message": {"content": "hello"}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14},
    }

    response = parse_openai_response(payload, fallback_model="fallback")

    assert response.content == "hello"
    assert response.tool_calls == ()
    assert response.usage is not None
    assert response.usage.total_tokens == 14
    assert response.model == "gpt-test"
    assert response.provider == "openai"


def test_parses_tool_calls() -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-9",
                            "type": "function",
                            "function": {
                                "name": "demo.order_status",
                                "arguments": '{"order_id": "1001"}',
                            },
                        }
                    ],
                }
            }
        ]
    }

    response = parse_openai_response(payload, fallback_model="fallback")

    assert response.tool_calls[0].name == "demo.order_status"
    assert response.tool_calls[0].arguments == {"order_id": "1001"}


def test_rejects_malformed_tool_arguments() -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "demo.order_status", "arguments": "{"}}
                    ]
                }
            }
        ]
    }

    with pytest.raises(LlmError) as error:
        parse_openai_response(payload, fallback_model="fallback")

    assert error.value.code == "LLM_BAD_TOOL_ARGUMENTS"


def test_rejects_response_without_choices() -> None:
    with pytest.raises(LlmError):
        parse_openai_response({"choices": []}, fallback_model="fallback")


def test_reports_unknown_usage_as_none() -> None:
    payload = {"choices": [{"message": {"content": "hi"}}]}

    response = parse_openai_response(payload, fallback_model="fallback")

    assert response.usage is None
