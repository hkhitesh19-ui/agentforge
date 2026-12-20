"""Node execution for the compiled graph.

Each node is wrapped so that every execution records a step, emits progress
events, enforces the step and time budget, and turns provider/tool/expression
failures into stable error codes. Summaries are deliberately terse: the UI shows
progress, not reasoning.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from agentforge_schema import (
    ConditionNode,
    EndNode,
    LlmNode,
    StartNode,
    SubAgentNode,
    ToolNode,
    WorkflowNode,
)

from agentforge_engine.compiler.errors import ExecutionError
from agentforge_engine.compiler.expressions import CompiledExpression, ExpressionError
from agentforge_engine.compiler.state import NodeStep, RunContext, ToolCallRecord, WorkflowState
from agentforge_engine.events import EngineEvent
from agentforge_engine.llm.base import ChatMessage, LlmAdapter, LlmError
from agentforge_engine.streaming import StreamingLlmAdapter
from agentforge_engine.tools.registry import ToolError, ToolRegistry

logger = logging.getLogger(__name__)

# A single LLM node may call tools before answering. Bounded so a model that
# keeps requesting tools cannot spin forever inside one node.
MAX_TOOL_ROUNDS = 4
MAX_TOOL_CONTEXT_CHARS = 4_000


@dataclass(frozen=True)
class NodeOutcome:
    updates: dict[str, Any]
    summary: str


@dataclass(frozen=True)
class NodeRuntime:
    adapter: LlmAdapter
    registry: ToolRegistry
    context: RunContext
    loop_targets: frozenset[str]
    expressions: Mapping[str, CompiledExpression]


def make_runner(
    node: WorkflowNode,
    *,
    registry: ToolRegistry,
    loop_targets: frozenset[str],
    expressions: Mapping[str, CompiledExpression],
) -> Any:
    async def runner(state: WorkflowState) -> dict[str, Any]:
        runtime = NodeRuntime(
            adapter=state["adapter"],
            registry=registry,
            context=state["context"],
            loop_targets=loop_targets,
            expressions=expressions,
        )
        await _check_cancel(runtime, node)
        _guard(node, runtime)

        started_wall = datetime.now(UTC)
        started_mono = time.monotonic()
        await _emit(runtime, EngineEvent(type="node_start", node_id=node.id, node_type=node.type))

        try:
            outcome = await _dispatch(node, state, runtime)
        except ExecutionError as exc:
            await _fail(runtime, node, started_wall, started_mono, exc.code, exc)
            raise
        except (ToolError, ExpressionError, LlmError) as exc:
            error = _as_execution_error(node, exc)
            await _fail(runtime, node, started_wall, started_mono, error.code, error)
            raise error from exc
        except Exception as exc:  # noqa: BLE001 - never leak internals to the client
            logger.exception("node %s failed unexpectedly", node.id)
            error = ExecutionError(
                "NODE_FAILED",
                f"Node {node.id} failed with {type(exc).__name__}",
                node_id=node.id,
            )
            await _fail(runtime, node, started_wall, started_mono, error.code, error)
            raise error from exc

        duration_ms = _elapsed_ms(started_mono)
        _record(runtime, node, started_wall, duration_ms, "ok", outcome.summary)
        await _emit(
            runtime,
            EngineEvent(
                type="node_end",
                node_id=node.id,
                node_type=node.type,
                status="ok",
                duration_ms=duration_ms,
                summary=outcome.summary,
            ),
        )
        return outcome.updates

    return runner


async def _dispatch(node: WorkflowNode, state: WorkflowState, runtime: NodeRuntime) -> NodeOutcome:
    if isinstance(node, StartNode):
        return await _run_start(node, state, runtime)
    if isinstance(node, LlmNode):
        return await _run_llm(node, state, runtime)
    if isinstance(node, ToolNode):
        return await _run_tool(node, state, runtime)
    if isinstance(node, ConditionNode):
        return await _run_condition(node, state, runtime)
    if isinstance(node, SubAgentNode):
        return await _run_sub_agent(node, state, runtime)
    if isinstance(node, EndNode):
        return await _run_end(node, state, runtime)
    raise ExecutionError(
        "NODE_TYPE_NOT_SUPPORTED", f"Unsupported node type: {node.type}", node_id=node.id
    )


async def _emit(runtime: NodeRuntime, event: EngineEvent) -> None:
    if runtime.context.on_event is not None:
        await runtime.context.on_event(event)


async def _check_cancel(runtime: NodeRuntime, node: WorkflowNode) -> None:
    if runtime.context.should_cancel is not None and await runtime.context.should_cancel():
        raise ExecutionError("CANCELLED", "Run was cancelled", node_id=node.id)


def _elapsed_ms(started_mono: float) -> int:
    return int((time.monotonic() - started_mono) * 1000)


def _as_execution_error(
    node: WorkflowNode, exc: ToolError | ExpressionError | LlmError
) -> ExecutionError:
    if isinstance(exc, ExpressionError):
        return ExecutionError("EXPRESSION_EVALUATION_FAILED", str(exc), node_id=node.id)
    return ExecutionError(exc.code, str(exc), node_id=node.id)


def _guard(node: WorkflowNode, runtime: NodeRuntime) -> None:
    context = runtime.context
    if context.total_visits >= context.limits.max_steps:
        raise ExecutionError(
            "STEP_LIMIT_EXCEEDED",
            f"Workflow exceeded maxSteps={context.limits.max_steps}",
            node_id=node.id,
        )
    if context.elapsed_seconds() > context.limits.timeout_seconds:
        raise ExecutionError(
            "TIMEOUT",
            f"Workflow exceeded its timeout of {context.limits.timeout_seconds:.1f}s",
            node_id=node.id,
        )

    visits = context.visits.get(node.id, 0) + 1
    context.visits[node.id] = visits

    if node.id in runtime.loop_targets:
        limit = context.limits.max_iterations
        if limit is None:
            raise ExecutionError(
                "LOOP_LIMIT_REQUIRED",
                f"Loop back into {node.id} has no iteration limit",
                node_id=node.id,
            )
        if visits > limit + 1:
            raise ExecutionError(
                "LOOP_LIMIT_EXCEEDED",
                f"Loop back into {node.id} exceeded maxIterations={limit}",
                node_id=node.id,
            )


async def _fail(
    runtime: NodeRuntime,
    node: WorkflowNode,
    started_wall: datetime,
    started_mono: float,
    code: str,
    exc: BaseException,
) -> None:
    duration_ms = _elapsed_ms(started_mono)
    summary = f"{node.type} failed ({code})"
    _record(runtime, node, started_wall, duration_ms, "error", summary, code)
    await _emit(
        runtime,
        EngineEvent(
            type="node_end",
            node_id=node.id,
            node_type=node.type,
            status="error",
            duration_ms=duration_ms,
            summary=summary,
            error_code=code,
        ),
    )


def _record(
    runtime: NodeRuntime,
    node: WorkflowNode,
    started_wall: datetime,
    duration_ms: int,
    status: Literal["ok", "error"],
    summary: str,
    error_code: str | None = None,
) -> None:
    runtime.context.steps.append(
        NodeStep(
            node_id=node.id,
            node_type=node.type,
            status=status,
            started_at=started_wall,
            duration_ms=duration_ms,
            summary=summary,
            error_code=error_code,
        )
    )


async def _run_start(node: StartNode, state: WorkflowState, runtime: NodeRuntime) -> NodeOutcome:
    return NodeOutcome(updates={}, summary="received workflow input")


async def _run_llm(node: LlmNode, state: WorkflowState, runtime: NodeRuntime) -> NodeOutcome:
    config = node.config
    specs = runtime.registry.specs(config.tools or [])

    conversation: list[ChatMessage] = []
    if config.system_prompt:
        conversation.append(ChatMessage(role="system", content=config.system_prompt))
    conversation.extend(state.get("messages", []))
    prior = state.get("output", {})
    if isinstance(prior, Mapping) and "result" in prior:
        payload = json.dumps(prior["result"], default=str)[:MAX_TOOL_CONTEXT_CHARS]
        conversation.append(
            ChatMessage(
                role="system",
                content=f"Tool result from the previous step (JSON): {payload}",
            )
        )
    new_messages: list[ChatMessage] = []

    if config.pattern == "plan_execute":
        plan_prompt = [
            ChatMessage(
                role="system",
                content=(
                    "Create a concise 2-4 step execution plan before using tools or answering. "
                    "Return only the numbered plan."
                ),
            ),
            *conversation,
        ]
        plan_resp = await runtime.adapter.complete(
            plan_prompt,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
        runtime.context.usages.append(plan_resp.usage)
        plan_text = (plan_resp.content or "").strip()
        if plan_text:
            conversation.append(
                ChatMessage(
                    role="system",
                    content=f"Follow this execution plan step by step:\n{plan_text}",
                )
            )

    rounds = 0
    while True:
        await _check_cancel(runtime, node)
        if runtime.context.elapsed_seconds() > runtime.context.limits.timeout_seconds:
            raise ExecutionError(
                "TIMEOUT",
                f"Workflow exceeded its timeout of {runtime.context.limits.timeout_seconds:.1f}s",
                node_id=node.id,
            )

        response = await runtime.adapter.complete(
            conversation,
            tools=specs,
            temperature=config.temperature,
            max_tokens=config.max_tokens,
        )
        runtime.context.usages.append(response.usage)

        if not response.tool_calls:
            text = response.content or ""
            await _emit_text(runtime, node, text)
            assistant = ChatMessage(role="assistant", content=text)
            conversation.append(assistant)
            new_messages.append(assistant)
            summary = "answered" if rounds == 0 else f"answered after {rounds} tool round(s)"
            return NodeOutcome(
                updates={"messages": new_messages, "output": {"text": text}},
                summary=summary,
            )

        if rounds >= MAX_TOOL_ROUNDS:
            raise ExecutionError(
                "TOOL_ROUND_LIMIT",
                f"LLM node {node.id} exceeded {MAX_TOOL_ROUNDS} tool rounds",
                node_id=node.id,
            )
        rounds += 1

        assistant = ChatMessage(
            role="assistant", content=response.content, tool_calls=response.tool_calls
        )
        conversation.append(assistant)
        new_messages.append(assistant)

        for call in response.tool_calls:
            await _emit(
                runtime,
                EngineEvent(type="tool_call", node_id=node.id, tool_name=call.name),
            )
            started = time.monotonic()
            try:
                result = await runtime.registry.execute(
                    call.name, call.arguments, approved=runtime.context.approvals
                )
                status: Literal["ok", "error"] = "ok"
            except ToolError as exc:
                # Give the model a chance to recover instead of killing the run.
                result = {"error": exc.code, "message": str(exc)}
                status = "error"
            duration_ms = _elapsed_ms(started)
            runtime.context.tool_calls.append(
                ToolCallRecord(tool_name=call.name, status=status, duration_ms=duration_ms)
            )
            await _emit(
                runtime,
                EngineEvent(
                    type="tool_result",
                    node_id=node.id,
                    tool_name=call.name,
                    status=status,
                    duration_ms=duration_ms,
                ),
            )
            tool_message = ChatMessage(
                role="tool",
                tool_call_id=call.id,
                content=json.dumps(result, default=str),
            )
            conversation.append(tool_message)
            new_messages.append(tool_message)


async def _emit_text(runtime: NodeRuntime, node: LlmNode | SubAgentNode, text: str) -> None:
    if not text:
        return
    if isinstance(runtime.adapter, StreamingLlmAdapter):
        async for delta in runtime.adapter.stream_text(text):
            await _emit(runtime, EngineEvent(type="token", node_id=node.id, delta=delta))
        return
    # Non-streaming providers deliver the whole message as one delta.
    await _emit(runtime, EngineEvent(type="token", node_id=node.id, delta=text))


async def _run_tool(node: ToolNode, state: WorkflowState, runtime: NodeRuntime) -> NodeOutcome:
    arguments = resolve_arguments(
        node.config.arguments or {}, state.get("input", {}), node_id=node.id
    )
    await _emit(
        runtime,
        EngineEvent(type="tool_call", node_id=node.id, tool_name=node.config.tool_name),
    )
    started = time.monotonic()
    try:
        result = await runtime.registry.execute(
            node.config.tool_name, arguments, approved=runtime.context.approvals
        )
    except ToolError as exc:
        duration_ms = _elapsed_ms(started)
        runtime.context.tool_calls.append(
            ToolCallRecord(tool_name=node.config.tool_name, status="error", duration_ms=duration_ms)
        )
        await _emit(
            runtime,
            EngineEvent(
                type="tool_result",
                node_id=node.id,
                tool_name=node.config.tool_name,
                status="error",
                duration_ms=duration_ms,
            ),
        )
        raise ExecutionError(exc.code, str(exc), node_id=node.id) from exc

    duration_ms = _elapsed_ms(started)
    runtime.context.tool_calls.append(
        ToolCallRecord(tool_name=node.config.tool_name, status="ok", duration_ms=duration_ms)
    )
    await _emit(
        runtime,
        EngineEvent(
            type="tool_result",
            node_id=node.id,
            tool_name=node.config.tool_name,
            status="ok",
            duration_ms=duration_ms,
        ),
    )
    return NodeOutcome(
        updates={"output": {"result": result}},
        summary=f"ran tool {node.config.tool_name}",
    )


async def _run_condition(
    node: ConditionNode, state: WorkflowState, runtime: NodeRuntime
) -> NodeOutcome:
    expression = runtime.expressions[node.id]
    variables = {
        "input": state.get("input", {}),
        "output": state.get("output", {}),
    }
    matched = expression.evaluate(variables)
    handle = "true" if matched else "false"
    return NodeOutcome(updates={"route": {node.id: handle}}, summary=f"routed to {handle}")


async def _run_sub_agent(
    node: SubAgentNode, state: WorkflowState, runtime: NodeRuntime
) -> NodeOutcome:
    """Execute a specialist child agent loop with bounded tool rounds."""
    config = node.config
    specs = runtime.registry.specs(config.tools or [])
    max_rounds = min(config.max_steps or 3, MAX_TOOL_ROUNDS)

    conversation: list[ChatMessage] = []
    system_text = config.instructions or f"Specialist sub-agent ({config.workflow_id or node.id})."
    conversation.append(ChatMessage(role="system", content=system_text))
    conversation.extend(state.get("messages", []))
    prior = state.get("output", {})
    if isinstance(prior, Mapping) and prior:
        payload = json.dumps(prior, default=str)[:MAX_TOOL_CONTEXT_CHARS]
        conversation.append(
            ChatMessage(role="system", content=f"Handoff context from parent workflow: {payload}")
        )

    rounds = 0
    while True:
        await _check_cancel(runtime, node)
        response = await runtime.adapter.complete(conversation, tools=specs)
        runtime.context.usages.append(response.usage)

        if not response.tool_calls:
            text = response.content or ""
            await _emit_text(runtime, node, text)
            assistant = ChatMessage(role="assistant", content=text)
            return NodeOutcome(
                updates={
                    "messages": [assistant],
                    "output": {"text": text, "subAgent": node.id},
                },
                summary=f"sub_agent completed ({rounds} tool round(s))",
            )

        if rounds >= max_rounds:
            raise ExecutionError(
                "SUB_AGENT_STEP_LIMIT",
                f"Sub-agent node {node.id} exceeded {max_rounds} tool rounds",
                node_id=node.id,
            )
        rounds += 1

        conversation.append(
            ChatMessage(role="assistant", content=response.content, tool_calls=response.tool_calls)
        )
        for call in response.tool_calls:
            await _emit(
                runtime, EngineEvent(type="tool_call", node_id=node.id, tool_name=call.name)
            )
            started = time.monotonic()
            try:
                result = await runtime.registry.execute(
                    call.name, call.arguments, approved=runtime.context.approvals
                )
                status: Literal["ok", "error"] = "ok"
            except ToolError as exc:
                result = {"error": exc.code, "message": str(exc)}
                status = "error"
            duration_ms = _elapsed_ms(started)
            runtime.context.tool_calls.append(
                ToolCallRecord(tool_name=call.name, status=status, duration_ms=duration_ms)
            )
            await _emit(
                runtime,
                EngineEvent(
                    type="tool_result",
                    node_id=node.id,
                    tool_name=call.name,
                    status=status,
                    duration_ms=duration_ms,
                ),
            )
            conversation.append(
                ChatMessage(
                    role="tool",
                    tool_call_id=call.id,
                    content=json.dumps(result, default=str)[:MAX_TOOL_CONTEXT_CHARS],
                )
            )


async def _run_end(node: EndNode, state: WorkflowState, runtime: NodeRuntime) -> NodeOutcome:
    final: Any = state.get("output", {})
    output_key = node.config.output_key
    if output_key:
        if not isinstance(final, Mapping) or output_key not in final:
            raise ExecutionError(
                "MISSING_OUTPUT_KEY",
                f"outputKey '{output_key}' is not present in the node output",
                node_id=node.id,
            )
        final = final[output_key]
    return NodeOutcome(updates={"final_output": final}, summary="completed")


def resolve_arguments(
    arguments: Mapping[str, Any],
    workflow_input: Mapping[str, Any],
    *,
    node_id: str,
) -> dict[str, Any]:
    """Resolve `input.path` references in tool arguments against the run input."""
    return {
        key: _resolve_value(value, workflow_input, node_id=node_id)
        for key, value in arguments.items()
    }


def _resolve_value(value: Any, workflow_input: Mapping[str, Any], *, node_id: str) -> Any:
    if isinstance(value, str) and value.startswith("input."):
        path = value[len("input.") :]
        current: Any = workflow_input
        for part in path.split("."):
            if not isinstance(current, Mapping) or part not in current:
                raise ExecutionError(
                    "TOOL_ARGUMENT_UNRESOLVED",
                    f"Tool argument path '{value}' was not found in the workflow input",
                    node_id=node_id,
                )
            current = current[part]
        return current
    if isinstance(value, Mapping):
        return {
            key: _resolve_value(item, workflow_input, node_id=node_id)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_resolve_value(item, workflow_input, node_id=node_id) for item in value]
    return value
