"""Shared graph validation for endpoints that persist or run a graph."""

from __future__ import annotations

from typing import Any

from agentforge_schema import WorkflowGraph, validate_workflow_graph
from fastapi import HTTPException


def ensure_valid_graph(graph: dict[str, Any]) -> WorkflowGraph:
    validation = validate_workflow_graph(graph)
    if not validation.ok or validation.graph is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "WORKFLOW_INVALID",
                "message": "Workflow document is invalid",
                "issues": [
                    issue.model_dump(by_alias=True, exclude_none=True)
                    for issue in validation.issues
                ],
            },
        )
    return validation.graph
