"""Graph validation mirroring `packages/shared-schema/src/validate.ts`.

JSON Schema can describe shapes but not graph semantics. These rules are the
same on the client (instant feedback) and on the server (authoritative check),
and both implementations are pinned by the shared fixture manifest.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from .workflow import WorkflowEdge, WorkflowGraph

GraphIssueCode = Literal[
    "DUPLICATE_NODE_ID",
    "MISSING_START",
    "MULTIPLE_START",
    "MISSING_END",
    "DUPLICATE_EDGE_ID",
    "EDGE_UNKNOWN_NODE",
    "SELF_LOOP",
    "START_HAS_INCOMING",
    "END_HAS_OUTGOING",
    "UNREACHABLE_NODE",
    "UNEXPECTED_CYCLE",
    "LOOP_LIMIT_REQUIRED",
    "LOOP_EDGE_OUTSIDE_CYCLE",
]

IssueCode = GraphIssueCode | Literal["INVALID_DOCUMENT"]

MAX_REPORTED_ISSUES = 50


class WorkflowIssue(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    code: IssueCode
    message: str
    node_id: str | None = None
    edge_id: str | None = None
    path: str | None = None


class WorkflowValidation(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ok: bool
    graph: WorkflowGraph | None = None
    issues: list[WorkflowIssue] = Field(default_factory=list)


def validate_workflow_graph(document: Any) -> WorkflowValidation:
    """Parse then check the graph. Never raises on bad input."""
    if not isinstance(document, dict):
        return WorkflowValidation(
            ok=False,
            issues=[
                WorkflowIssue(
                    code="INVALID_DOCUMENT",
                    message="Workflow document must be a JSON object.",
                )
            ],
        )

    try:
        graph = WorkflowGraph.model_validate(document)
    except ValidationError as exc:
        return WorkflowValidation(ok=False, issues=_document_issues(exc))

    issues = _structural_issues(graph)
    if issues:
        return WorkflowValidation(ok=False, issues=issues[:MAX_REPORTED_ISSUES])
    return WorkflowValidation(ok=True, graph=graph, issues=[])


def _document_issues(error: ValidationError) -> list[WorkflowIssue]:
    issues: list[WorkflowIssue] = []
    for detail in error.errors()[:MAX_REPORTED_ISSUES]:
        location = ".".join(str(part) for part in detail["loc"]) or None
        issues.append(
            WorkflowIssue(
                code="INVALID_DOCUMENT",
                message=detail["msg"],
                path=location,
            )
        )
    return issues


def _structural_issues(graph: WorkflowGraph) -> list[WorkflowIssue]:
    issues: list[WorkflowIssue] = []

    node_ids: set[str] = set()
    for node in graph.nodes:
        if node.id in node_ids:
            issues.append(
                WorkflowIssue(
                    code="DUPLICATE_NODE_ID",
                    message=f'Node id "{node.id}" is used more than once.',
                    node_id=node.id,
                )
            )
        node_ids.add(node.id)

    starts = [node for node in graph.nodes if node.type == "start"]
    ends = [node for node in graph.nodes if node.type == "end"]

    if not starts:
        issues.append(
            WorkflowIssue(code="MISSING_START", message="Workflow needs exactly one start node.")
        )
    if len(starts) > 1:
        issues.append(
            WorkflowIssue(
                code="MULTIPLE_START",
                message=f"Workflow has {len(starts)} start nodes; exactly one is allowed.",
            )
        )
    if not ends:
        issues.append(
            WorkflowIssue(code="MISSING_END", message="Workflow needs at least one end node.")
        )

    edge_ids: set[str] = set()
    for edge in graph.edges:
        if edge.id in edge_ids:
            issues.append(
                WorkflowIssue(
                    code="DUPLICATE_EDGE_ID",
                    message=f'Edge id "{edge.id}" is used more than once.',
                    edge_id=edge.id,
                )
            )
        edge_ids.add(edge.id)

        if edge.source == edge.target:
            issues.append(
                WorkflowIssue(
                    code="SELF_LOOP",
                    message=f'Edge "{edge.id}" connects node "{edge.source}" to itself.',
                    edge_id=edge.id,
                    node_id=edge.source,
                )
            )

        unknown = [node_id for node_id in (edge.source, edge.target) if node_id not in node_ids]
        if unknown:
            issues.append(
                WorkflowIssue(
                    code="EDGE_UNKNOWN_NODE",
                    message=f'Edge "{edge.id}" references unknown node(s): {", ".join(unknown)}.',
                    edge_id=edge.id,
                )
            )

    usable_edges = [
        edge
        for edge in graph.edges
        if edge.source in node_ids and edge.target in node_ids and edge.source != edge.target
    ]

    for start in starts:
        if any(edge.target == start.id for edge in graph.edges):
            issues.append(
                WorkflowIssue(
                    code="START_HAS_INCOMING",
                    message=f'Start node "{start.id}" must not have incoming edges.',
                    node_id=start.id,
                )
            )

    for end in ends:
        if any(edge.source == end.id for edge in graph.edges):
            issues.append(
                WorkflowIssue(
                    code="END_HAS_OUTGOING",
                    message=f'End node "{end.id}" must not have outgoing edges.',
                    node_id=end.id,
                )
            )

    if len(starts) == 1:
        reachable = _reachable_from(starts[0].id, usable_edges)
        for node in graph.nodes:
            if node.id not in reachable:
                issues.append(
                    WorkflowIssue(
                        code="UNREACHABLE_NODE",
                        message=f'Node "{node.id}" cannot be reached from the start node.',
                        node_id=node.id,
                    )
                )

    edges_by_id = {edge.id: edge for edge in graph.edges}
    for cycle in _find_cycles(usable_edges):
        if not any(edges_by_id[edge_id].is_loop for edge_id in cycle):
            issues.append(
                WorkflowIssue(
                    code="UNEXPECTED_CYCLE",
                    message=(
                        f"Cycle {' -> '.join(cycle)} is not an explicit loop. Mark the back edge "
                        "with isLoop and set settings.maxIterations."
                    ),
                    edge_id=cycle[0],
                )
            )

    loop_edges = [edge for edge in graph.edges if edge.is_loop]
    if loop_edges and graph.settings.max_iterations is None:
        issues.append(
            WorkflowIssue(
                code="LOOP_LIMIT_REQUIRED",
                message="Workflows with loop edges must set settings.maxIterations.",
                edge_id=loop_edges[0].id,
            )
        )

    for edge in loop_edges:
        if edge.source == edge.target:
            continue
        if edge.source not in _reachable_from(edge.target, usable_edges):
            issues.append(
                WorkflowIssue(
                    code="LOOP_EDGE_OUTSIDE_CYCLE",
                    message=(
                        f'Edge "{edge.id}" is marked isLoop but does not return to its source node.'
                    ),
                    edge_id=edge.id,
                )
            )

    return issues


def _build_adjacency(edges: list[WorkflowEdge]) -> dict[str, list[WorkflowEdge]]:
    adjacency: dict[str, list[WorkflowEdge]] = {}
    for edge in edges:
        adjacency.setdefault(edge.source, []).append(edge)
    return adjacency


def _reachable_from(start_id: str, edges: list[WorkflowEdge]) -> set[str]:
    adjacency = _build_adjacency(edges)
    visited = {start_id}
    queue = [start_id]

    while queue:
        current = queue.pop(0)
        for edge in adjacency.get(current, []):
            if edge.target not in visited:
                visited.add(edge.target)
                queue.append(edge.target)
    return visited


def _find_cycles(edges: list[WorkflowEdge]) -> list[list[str]]:
    """Return each distinct cycle as the ordered edge ids that form it."""
    adjacency = _build_adjacency(edges)
    state: dict[str, int] = {}
    path: list[WorkflowEdge] = []
    cycles: list[list[str]] = []
    seen: set[str] = set()

    def visit(node_id: str) -> None:
        state[node_id] = 1
        for edge in adjacency.get(node_id, []):
            next_state = state.get(edge.target, 0)
            if next_state == 1:
                cycle_start = next(
                    (
                        index
                        for index, candidate in enumerate(path)
                        if candidate.source == edge.target
                    ),
                    0,
                )
                cycle = [candidate.id for candidate in path[cycle_start:]] + [edge.id]
                key = "|".join(sorted(cycle))
                if key not in seen:
                    seen.add(key)
                    cycles.append(cycle)
            elif next_state == 0:
                path.append(edge)
                visit(edge.target)
                path.pop()
        state[node_id] = 2

    for node_id in list(adjacency):
        if state.get(node_id, 0) == 0:
            visit(node_id)
    return cycles
