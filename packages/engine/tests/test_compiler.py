import asyncio
import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

import pytest
from agentforge_schema import validate_workflow_graph

from agentforge_engine.compiler import CompiledWorkflow, CompileError, compile_workflow
from agentforge_engine.compiler.runner import aggregate_usage
from agentforge_engine.llm.base import ChatMessage, LlmResponse, TokenUsage, ToolCall, ToolSpec
from agentforge_engine.llm.mock import MockLlm, text_response, tool_call_response
from agentforge_engine.tools.demo import build_demo_registry


def node(node_id: str, node_type: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": node_id, "type": node_type}
    if config is not None:
        entry["config"] = config
    return entry


def edge(
    edge_id: str,
    source: str,
    target: str,
    handle: str | None = None,
    loop: bool = False,
) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": edge_id, "source": source, "target": target}
    if handle is not None:
        entry["sourceHandle"] = handle
    if loop:
        entry["isLoop"] = True
    return entry


def document(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schemaVersion": "1",
        "name": "test workflow",
        "nodes": nodes,
        "edges": edges,
    }
    if settings is not None:
        doc["settings"] = settings
    return doc


def compile_document(doc: dict[str, Any]) -> CompiledWorkflow:
    result = validate_workflow_graph(doc)
    assert result.ok, result.issues
    assert result.graph is not None
    return compile_workflow(result.graph, registry=build_demo_registry())


LINEAR = document(
    [
        node("start", "start"),
        node("answer", "llm", {"systemPrompt": "Be brief."}),
        node("end", "end", {"outputKey": "text"}),
    ],
    [edge("e1", "start", "answer"), edge("e2", "answer", "end")],
)

BRANCHING = document(
    [
        node("start", "start"),
        node("classify", "condition", {"expression": "input.intent == 'order_status'"}),
        node(
            "lookup",
            "tool",
            {"toolName": "demo.order_status", "arguments": {"order_id": "input.orderId"}},
        ),
        node("answer", "llm"),
        node("end", "end"),
    ],
    [
        edge("e1", "start", "classify"),
        edge("e2", "classify", "lookup", "true"),
        edge("e3", "classify", "answer", "false"),
        edge("e4", "lookup", "end"),
        edge("e5", "answer", "end"),
    ],
)

LOOP = document(
    [
        node("start", "start"),
        node("draft", "llm"),
        node("check", "condition", {"expression": "output.text == 'retry'"}),
        node("end", "end", {"outputKey": "text"}),
    ],
    [
        edge("e1", "start", "draft"),
        edge("e2", "draft", "check"),
        # expression is true while the draft is still "retry", so true loops back
        edge("e3", "check", "end", "false"),
        edge("e4", "check", "draft", "true", loop=True),
    ],
    {"maxSteps": 20, "maxIterations": 1},
)


class SlowAdapter:
    provider = "slow"
    model = "slow-1"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmResponse:
        await asyncio.sleep(1.2)
        return LlmResponse(content="late")


async def test_linear_workflow_runs_with_mock_llm() -> None:
    compiled = compile_document(LINEAR)
    adapter = MockLlm([text_response("Order 1001 shipped.")])

    result = await compiled.run({"question": "where is 1001?"}, adapter)

    assert result.status == "succeeded"
    assert result.output == "Order 1001 shipped."
    assert [step.node_id for step in result.steps] == ["start", "answer", "end"]
    assert all(step.status == "ok" for step in result.steps)
    assert result.usage is None
    assert result.provider == "mock"
    assert result.error is None


async def test_condition_routes_true_branch_to_tool() -> None:
    compiled = compile_document(BRANCHING)
    adapter = MockLlm([])

    result = await compiled.run({"intent": "order_status", "orderId": "1001"}, adapter)

    assert result.status == "succeeded"
    assert result.output == {"result": {"found": True, "orderId": "1001", "status": "shipped"}}
    assert adapter.calls == []
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].tool_name == "demo.order_status"
    assert result.tool_calls[0].status == "ok"


async def test_condition_routes_false_branch_to_llm() -> None:
    compiled = compile_document(BRANCHING)
    adapter = MockLlm([text_response("I can only help with orders.")])

    result = await compiled.run({"intent": "smalltalk"}, adapter)

    assert result.status == "succeeded"
    assert result.output == {"text": "I can only help with orders."}
    assert result.tool_calls == []
    assert [step.node_id for step in result.steps] == ["start", "classify", "answer", "end"]


async def test_llm_node_calls_a_tool_then_answers() -> None:
    compiled = compile_document(
        document(
            [
                node("start", "start"),
                node("agent", "llm", {"tools": ["demo.order_status"]}),
                node("end", "end", {"outputKey": "text"}),
            ],
            [edge("e1", "start", "agent"), edge("e2", "agent", "end")],
        )
    )
    call = ToolCall(id="call-1", name="demo.order_status", arguments={"order_id": "1001"})
    adapter = MockLlm([tool_call_response([call]), text_response("It has shipped.")])

    result = await compiled.run({"question": "where is 1001?"}, adapter)

    assert result.status == "succeeded"
    assert result.output == "It has shipped."
    assert [step.node_id for step in result.steps] == ["start", "agent", "end"]
    assert result.steps[1].summary == "answered after 1 tool round(s)"
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].status == "ok"

    second_call = adapter.calls[1]
    assert second_call[-1].role == "tool"
    assert '"status": "shipped"' in (second_call[-1].content or "")


async def test_invalid_tool_arguments_are_fed_back_to_the_model() -> None:
    compiled = compile_document(
        document(
            [
                node("start", "start"),
                node("agent", "llm", {"tools": ["demo.order_status"]}),
                node("end", "end", {"outputKey": "text"}),
            ],
            [edge("e1", "start", "agent"), edge("e2", "agent", "end")],
        )
    )
    bad_call = ToolCall(id="call-1", name="demo.order_status", arguments={"order_id": 123})
    adapter = MockLlm([tool_call_response([bad_call]), text_response("I need a valid order id.")])

    result = await compiled.run({"question": "where is my order?"}, adapter)

    assert result.status == "succeeded"
    assert result.tool_calls[0].status == "error"
    tool_message = adapter.calls[1][-1]
    assert tool_message.role == "tool"
    assert "TOOL_INPUT_INVALID" in (tool_message.content or "")


async def test_loop_stops_when_the_condition_is_satisfied() -> None:
    compiled = compile_document(LOOP)
    adapter = MockLlm([text_response("retry"), text_response("done")])

    result = await compiled.run({}, adapter)

    assert result.status == "succeeded"
    assert result.output == "done"
    assert [step.node_id for step in result.steps] == [
        "start",
        "draft",
        "check",
        "draft",
        "check",
        "end",
    ]


async def test_loop_iteration_limit_is_enforced() -> None:
    compiled = compile_document(LOOP)
    adapter = MockLlm([text_response("retry"), text_response("retry"), text_response("retry")])

    result = await compiled.run({}, adapter)

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "LOOP_LIMIT_EXCEEDED"
    assert len(adapter.calls) == 2


async def test_step_limit_is_enforced() -> None:
    compiled = compile_document(
        document(
            [
                node("start", "start"),
                node("answer", "llm"),
                node("end", "end"),
            ],
            [edge("e1", "start", "answer"), edge("e2", "answer", "end")],
            {"maxSteps": 2},
        )
    )

    result = await compiled.run({}, MockLlm([text_response("x")]))

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "STEP_LIMIT_EXCEEDED"
    assert [step.node_id for step in result.steps] == ["start", "answer"]


async def test_timeout_is_enforced() -> None:
    compiled = compile_document(
        document(
            [node("start", "start"), node("answer", "llm"), node("end", "end")],
            [edge("e1", "start", "answer"), edge("e2", "answer", "end")],
            {"timeoutMs": 1000},
        )
    )

    result = await compiled.run({}, SlowAdapter())

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "TIMEOUT"


async def test_unresolved_tool_argument_fails_the_run() -> None:
    compiled = compile_document(
        document(
            [
                node("start", "start"),
                node(
                    "lookup",
                    "tool",
                    {"toolName": "demo.order_status", "arguments": {"order_id": "input.missing"}},
                ),
                node("end", "end"),
            ],
            [edge("e1", "start", "lookup"), edge("e2", "lookup", "end")],
        )
    )

    result = await compiled.run({"question": "x"}, MockLlm([]))

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "TOOL_ARGUMENT_UNRESOLVED"
    assert result.error.node_id == "lookup"


def test_unsupported_node_type_fails_to_compile() -> None:
    doc = document(
        [node("start", "start"), node("memory", "memory"), node("end", "end")],
        [edge("e1", "start", "memory"), edge("e2", "memory", "end")],
    )

    with pytest.raises(CompileError) as error:
        compile_document(doc)

    assert error.value.code == "NODE_TYPE_NOT_SUPPORTED"
    assert "P5" in error.value.message


def test_unknown_tool_fails_to_compile() -> None:
    doc = document(
        [
            node("start", "start"),
            node("lookup", "tool", {"toolName": "not.registered"}),
            node("end", "end"),
        ],
        [edge("e1", "start", "lookup"), edge("e2", "lookup", "end")],
    )

    with pytest.raises(CompileError) as error:
        compile_document(doc)

    assert error.value.code == "UNKNOWN_TOOL"


def test_condition_requires_both_branches() -> None:
    doc = document(
        [
            node("start", "start"),
            node("check", "condition", {"expression": "input.ok == 'yes'"}),
            node("answer", "llm"),
            node("end", "end"),
        ],
        [
            edge("e1", "start", "check"),
            edge("e2", "check", "answer", "true"),
            edge("e3", "answer", "end"),
        ],
    )

    with pytest.raises(CompileError) as error:
        compile_document(doc)

    assert error.value.code == "MISSING_CONDITION_HANDLE"
    assert "false" in error.value.message


def test_unsafe_condition_expression_fails_to_compile() -> None:
    doc = document(
        [
            node("start", "start"),
            node("check", "condition", {"expression": "input.__class__"}),
            node("answer", "llm"),
            node("end", "end"),
        ],
        [
            edge("e1", "start", "check"),
            edge("e2", "check", "answer", "true"),
            edge("e3", "check", "end", "false"),
            edge("e4", "answer", "end"),
        ],
    )

    with pytest.raises(CompileError) as error:
        compile_document(doc)

    assert error.value.code == "UNSAFE_EXPRESSION"


def test_dead_end_node_fails_to_compile() -> None:
    doc = document(
        [
            node("start", "start"),
            node("dead", "llm"),
            node("end", "end"),
        ],
        [edge("e1", "start", "dead"), edge("e2", "start", "end")],
    )

    with pytest.raises(CompileError) as error:
        compile_document(doc)

    assert error.value.code == "DEAD_END_NODE"


def test_plan_records_limits_and_loop_targets() -> None:
    compiled = compile_document(LOOP)

    assert compiled.plan.loop_targets == frozenset({"draft"})
    assert compiled.plan.max_iterations == 1
    assert compiled.plan.timeout_seconds == 60.0


async def test_run_records_do_not_expose_prompts_or_tool_arguments() -> None:
    compiled = compile_document(
        document(
            [
                node("start", "start"),
                node(
                    "agent",
                    "llm",
                    {"systemPrompt": "SECRET_SYSTEM_PROMPT", "tools": ["demo.order_status"]},
                ),
                node("end", "end", {"outputKey": "text"}),
            ],
            [edge("e1", "start", "agent"), edge("e2", "agent", "end")],
        )
    )
    call = ToolCall(id="call-1", name="demo.order_status", arguments={"order_id": "1001"})
    adapter = MockLlm([tool_call_response([call]), text_response("shipped")])

    result = await compiled.run({"question": "where is order 1001?"}, adapter)

    rendered = json.dumps(
        {
            "steps": [asdict(step) for step in result.steps],
            "toolCalls": [asdict(tool_call) for tool_call in result.tool_calls],
        },
        default=str,
    )
    assert "SECRET_SYSTEM_PROMPT" not in rendered
    assert "1001" not in rendered
    assert "where is order" not in rendered


def test_usage_aggregation_is_honest() -> None:
    assert aggregate_usage([]) is None
    assert aggregate_usage([None]) is None
    assert (
        aggregate_usage([TokenUsage(prompt_tokens=1, completion_tokens=2, total_tokens=3), None])
        is None
    )
    assert aggregate_usage(
        [
            TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            TokenUsage(prompt_tokens=4, completion_tokens=6, total_tokens=10),
        ]
    ) == TokenUsage(prompt_tokens=14, completion_tokens=11, total_tokens=25)


async def test_shared_basic_fixture_runs(load_fixture: Any) -> None:
    compiled = compile_document(load_fixture("valid/basic-linear.json"))

    result = await compiled.run(
        {"question": "Where is order 42?"}, MockLlm([text_response("Shipped.")])
    )

    assert result.status == "succeeded"
    assert result.output == "Shipped."
