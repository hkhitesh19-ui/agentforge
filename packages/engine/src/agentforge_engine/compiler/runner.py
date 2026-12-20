"""Run a compiled graph and produce a result the API can return as-is.

Limits are enforced twice: a guard before every node (steps, wall clock, loop
iterations) and an outer asyncio timeout as a hard stop for a slow provider.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from langgraph.errors import GraphRecursionError

from agentforge_engine.compiler.errors import ExecutionError
from agentforge_engine.compiler.expressions import CompiledExpression, ExpressionError
from agentforge_engine.compiler.state import (
    CancelCheck,
    CompiledPlan,
    EventEmitter,
    NodeStep,
    RunContext,
    RunLimits,
    ToolCallRecord,
    WorkflowState,
)
from agentforge_engine.llm.base import ChatMessage, LlmAdapter, LlmError, TokenUsage
from agentforge_engine.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

TIMEOUT_GRACE_SECONDS = 1.0


@dataclass(frozen=True)
class RunFailure:
    code: str
    message: str
    node_id: str | None = None


@dataclass(frozen=True)
class RunResult:
    status: Literal["succeeded", "failed"]
    provider: str
    model: str
    output: Any
    steps: list[NodeStep]
    tool_calls: list[ToolCallRecord]
    usage: TokenUsage | None
    error: RunFailure | None


def aggregate_usage(usages: list[TokenUsage | None]) -> TokenUsage | None:
    """Sum usage only when every LLM call reported it; otherwise report unknown."""
    reported = [item for item in usages if item is not None]
    if not reported or len(reported) != len(usages):
        return None
    return TokenUsage(
        prompt_tokens=sum(item.prompt_tokens for item in reported),
        completion_tokens=sum(item.completion_tokens for item in reported),
        total_tokens=sum(item.total_tokens for item in reported),
    )


async def run_compiled(
    *,
    app: Any,
    plan: CompiledPlan,
    registry: ToolRegistry,
    expressions: Mapping[str, CompiledExpression],
    workflow_input: dict[str, Any],
    adapter: LlmAdapter,
    on_event: EventEmitter | None = None,
    should_cancel: CancelCheck | None = None,
    initial_messages: list[ChatMessage] | None = None,
    approvals: frozenset[str] = frozenset(),
) -> RunResult:
    context = RunContext(
        approvals=approvals,
        limits=RunLimits(
            max_steps=plan.max_steps,
            timeout_seconds=plan.timeout_seconds,
            max_iterations=plan.max_iterations,
        ),
        on_event=on_event,
        should_cancel=should_cancel,
    )
    initial: WorkflowState = {
        "input": workflow_input,
        "messages": [
            *(initial_messages or []),
            ChatMessage(
                role="user", content=json.dumps(workflow_input, sort_keys=True, default=str)
            ),
        ],
        "output": {},
        "route": {},
        "context": context,
        "adapter": adapter,
    }
    recursion_limit = plan.max_steps + len(plan.node_ids) + 5

    try:
        final_state = await asyncio.wait_for(
            app.ainvoke(initial, config={"recursion_limit": recursion_limit}),
            timeout=plan.timeout_seconds + TIMEOUT_GRACE_SECONDS,
        )
    except TimeoutError:
        return _failed(
            context, adapter, "TIMEOUT", f"Workflow exceeded {plan.timeout_seconds:.1f}s"
        )
    except GraphRecursionError:
        return _failed(
            context,
            adapter,
            "STEP_LIMIT_EXCEEDED",
            "Workflow exceeded the compiled graph recursion limit",
        )
    except ExecutionError as exc:
        return _failed(context, adapter, exc.code, exc.message, exc.node_id)
    except LlmError as exc:
        return _failed(context, adapter, exc.code, str(exc))
    except ExpressionError as exc:
        return _failed(context, adapter, "EXPRESSION_EVALUATION_FAILED", str(exc))
    except Exception as exc:  # noqa: BLE001 - unexpected failures must not leak internals
        logger.exception("workflow run failed unexpectedly")
        return _failed(
            context,
            adapter,
            "INTERNAL_ERROR",
            f"Unexpected error: {type(exc).__name__}",
        )

    return RunResult(
        status="succeeded",
        provider=adapter.provider,
        model=adapter.model,
        output=final_state.get("final_output"),
        steps=list(context.steps),
        tool_calls=list(context.tool_calls),
        usage=aggregate_usage(context.usages),
        error=None,
    )


def _failed(
    context: RunContext,
    adapter: LlmAdapter,
    code: str,
    message: str,
    node_id: str | None = None,
) -> RunResult:
    return RunResult(
        status="failed",
        provider=adapter.provider,
        model=adapter.model,
        output=None,
        steps=list(context.steps),
        tool_calls=list(context.tool_calls),
        usage=aggregate_usage(context.usages),
        error=RunFailure(code=code, message=message, node_id=node_id),
    )
