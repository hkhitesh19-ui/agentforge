"""Compile a validated WorkflowGraph into a LangGraph StateGraph.

The compiler refuses anything it cannot execute faithfully instead of silently
dropping nodes: unsupported node types, unregistered tools, ambiguous condition
branches and dead ends all fail here with a stable error code.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import Any

from agentforge_schema import (
    ConditionNode,
    EndNode,
    LlmNode,
    StartNode,
    SubAgentNode,
    ToolNode,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
)
from langgraph.graph import END, START, StateGraph

from agentforge_engine.compiler.errors import CompileError, ExecutionError
from agentforge_engine.compiler.expressions import (
    CompiledExpression,
    ExpressionError,
    compile_expression,
)
from agentforge_engine.compiler.nodes import make_runner
from agentforge_engine.compiler.runner import RunResult, run_compiled
from agentforge_engine.compiler.state import CancelCheck, CompiledPlan, EventEmitter, WorkflowState
from agentforge_engine.llm.base import ChatMessage, LlmAdapter
from agentforge_engine.tools.registry import ToolRegistry

UNSUPPORTED_NODE_PHASES: dict[str, str] = {
    "memory": "P5 (memory and sessions)",
    "human_approval": "P8 (approval for consequential actions)",
}

CONDITION_HANDLES = ("true", "false")


@dataclass
class CompiledWorkflow:
    graph: WorkflowGraph
    plan: CompiledPlan
    registry: ToolRegistry
    expressions: dict[str, CompiledExpression]
    app: Any

    async def run(
        self,
        workflow_input: dict[str, Any],
        adapter: LlmAdapter,
        *,
        on_event: EventEmitter | None = None,
        should_cancel: CancelCheck | None = None,
        initial_messages: list[ChatMessage] | None = None,
        approvals: frozenset[str] = frozenset(),
    ) -> RunResult:
        return await run_compiled(
            app=self.app,
            plan=self.plan,
            registry=self.registry,
            expressions=self.expressions,
            workflow_input=workflow_input,
            adapter=adapter,
            on_event=on_event,
            should_cancel=should_cancel,
            initial_messages=initial_messages,
            approvals=approvals,
        )


def compile_workflow(graph: WorkflowGraph, *, registry: ToolRegistry) -> CompiledWorkflow:
    starts = [node for node in graph.nodes if isinstance(node, StartNode)]
    if len(starts) != 1:
        raise CompileError("MISSING_START", "Compiled workflows need exactly one start node")

    loop_targets = frozenset(edge.target for edge in graph.edges if edge.is_loop)
    max_iterations = graph.settings.max_iterations
    if loop_targets and max_iterations is None:
        raise CompileError("LOOP_LIMIT_REQUIRED", "Loop edges require settings.maxIterations")

    outgoing: dict[str, list[WorkflowEdge]] = defaultdict(list)
    for edge in graph.edges:
        outgoing[edge.source].append(edge)

    expressions: dict[str, CompiledExpression] = {}
    for node in graph.nodes:
        _validate_node(node, registry, outgoing, expressions)

    builder = StateGraph(WorkflowState)
    for node in graph.nodes:
        builder.add_node(
            node.id,
            make_runner(
                node,
                registry=registry,
                loop_targets=loop_targets,
                expressions=expressions,
            ),
        )

    builder.add_edge(START, starts[0].id)
    for node in graph.nodes:
        if isinstance(node, ConditionNode):
            builder.add_conditional_edges(
                node.id, _router(node.id), _condition_mapping(node, outgoing)
            )
        elif isinstance(node, EndNode):
            builder.add_edge(node.id, END)
        else:
            for edge in outgoing[node.id]:
                builder.add_edge(node.id, edge.target)

    plan = CompiledPlan(
        node_ids=tuple(node.id for node in graph.nodes),
        node_types={node.id: node.type for node in graph.nodes},
        loop_targets=loop_targets,
        max_steps=graph.settings.max_steps,
        timeout_seconds=graph.settings.timeout_ms / 1000,
        max_iterations=max_iterations,
    )
    return CompiledWorkflow(
        graph=graph,
        plan=plan,
        registry=registry,
        expressions=expressions,
        app=builder.compile(),
    )


def _validate_node(
    node: WorkflowNode,
    registry: ToolRegistry,
    outgoing: Mapping[str, list[WorkflowEdge]],
    expressions: dict[str, CompiledExpression],
) -> None:
    if node.type in UNSUPPORTED_NODE_PHASES:
        phase = UNSUPPORTED_NODE_PHASES[node.type]
        raise CompileError(
            "NODE_TYPE_NOT_SUPPORTED",
            f"Node type '{node.type}' is not supported yet; it is planned for {phase}.",
            node_id=node.id,
        )

    if isinstance(node, ToolNode) and not registry.has(node.config.tool_name):
        raise CompileError(
            "UNKNOWN_TOOL",
            f"Tool '{node.config.tool_name}' is not registered",
            node_id=node.id,
        )

    if isinstance(node, LlmNode):
        for name in node.config.tools or []:
            if not registry.has(name):
                raise CompileError(
                    "UNKNOWN_TOOL", f"Tool '{name}' is not registered", node_id=node.id
                )

    if isinstance(node, SubAgentNode):
        if not node.config.instructions and not node.config.workflow_id:
            raise CompileError(
                "SUB_AGENT_CONFIG_REQUIRED",
                f"Sub-agent node '{node.id}' requires instructions or workflowId",
                node_id=node.id,
            )
        for name in node.config.tools or []:
            if not registry.has(name):
                raise CompileError(
                    "UNKNOWN_TOOL", f"Tool '{name}' is not registered", node_id=node.id
                )

    if isinstance(node, ConditionNode):
        _compile_condition(node, outgoing[node.id], expressions)

    if not isinstance(node, EndNode) and not outgoing[node.id]:
        raise CompileError(
            "DEAD_END_NODE",
            f"Node '{node.id}' has no outgoing edge; connect it or make it an end node",
            node_id=node.id,
        )


def _compile_condition(
    node: ConditionNode,
    edges: list[WorkflowEdge],
    expressions: dict[str, CompiledExpression],
) -> None:
    try:
        expressions[node.id] = compile_expression(node.config.expression)
    except ExpressionError as exc:
        raise CompileError(exc.code, str(exc), node_id=node.id) from exc

    handles = [edge.source_handle for edge in edges]
    if any(handle is None for handle in handles):
        raise CompileError(
            "MISSING_CONDITION_HANDLE",
            f"Edges out of condition node '{node.id}' need sourceHandle 'true' or 'false'",
            node_id=node.id,
        )
    present = [handle for handle in handles if handle is not None]
    if len(set(present)) != len(present):
        raise CompileError(
            "DUPLICATE_CONDITION_HANDLE",
            f"Condition node '{node.id}' has more than one edge for the same branch",
            node_id=node.id,
        )
    for handle in present:
        if handle not in CONDITION_HANDLES:
            raise CompileError(
                "INVALID_CONDITION_HANDLE",
                f"Unsupported condition handle '{handle}'; use 'true' or 'false'",
                node_id=node.id,
            )
    missing = [handle for handle in CONDITION_HANDLES if handle not in present]
    if missing:
        raise CompileError(
            "MISSING_CONDITION_HANDLE",
            f"Condition node '{node.id}' is missing the '{missing[0]}' branch",
            node_id=node.id,
        )


def _condition_mapping(
    node: ConditionNode, outgoing: Mapping[str, list[WorkflowEdge]]
) -> dict[Hashable, str]:
    return {edge.source_handle or "": edge.target for edge in outgoing[node.id]}


def _router(node_id: str) -> Any:
    def route(state: WorkflowState) -> str:
        handle = state.get("route", {}).get(node_id)
        if handle is None:
            raise ExecutionError(
                "ROUTE_MISSING",
                f"Condition node '{node_id}' produced no route",
                node_id=node_id,
            )
        return handle

    return route
