"""Workflow endpoints.

P1 exposes validation and a synchronous test run. Runs are not persisted and
not queued yet - queueing, SSE streaming and run history are P2/P7.
"""

from __future__ import annotations

from typing import Annotated, Any

from agentforge_engine.compiler import CompileError, compile_workflow
from agentforge_engine.compiler.runner import RunResult
from agentforge_engine.llm import ProviderNotConfigured, create_adapter
from agentforge_schema import WorkflowValidation, validate_workflow_graph
from fastapi import APIRouter, Body, HTTPException

from app.api.models import (
    ExecuteWorkflowRequest,
    ExecuteWorkflowResponse,
    NodeStepResponse,
    RunErrorResponse,
    ToolCallResponse,
    UsageResponse,
)
from app.services.tools import default_registry

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


@router.post("/validate", response_model=WorkflowValidation)
async def validate_workflow(document: Annotated[dict[str, Any], Body()]) -> WorkflowValidation:
    """Validate a workflow document with the same contract the canvas uses."""
    return validate_workflow_graph(document)


@router.post("/execute", response_model=ExecuteWorkflowResponse)
async def execute_workflow(request: ExecuteWorkflowRequest) -> ExecuteWorkflowResponse:
    """Compile and run a workflow once, synchronously, with the selected provider.

    The default provider is the deterministic mock, so this endpoint works in
    CI and demos without provider keys.
    """
    validation = validate_workflow_graph(request.graph)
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

    try:
        adapter = create_adapter(request.provider, model=request.model)
    except ProviderNotConfigured as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc

    try:
        compiled = compile_workflow(validation.graph, registry=default_registry())
    except CompileError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message, "nodeId": exc.node_id},
        ) from exc

    result = await compiled.run(request.input, adapter)
    return _to_response(result)


def _to_response(result: RunResult) -> ExecuteWorkflowResponse:
    return ExecuteWorkflowResponse(
        status=result.status,
        provider=result.provider,
        model=result.model,
        output=result.output,
        steps=[
            NodeStepResponse(
                node_id=step.node_id,
                node_type=step.node_type,
                status=step.status,
                started_at=step.started_at,
                duration_ms=step.duration_ms,
                summary=step.summary,
                error_code=step.error_code,
            )
            for step in result.steps
        ],
        tool_calls=[
            ToolCallResponse(
                tool_name=tool_call.tool_name,
                status=tool_call.status,
                duration_ms=tool_call.duration_ms,
            )
            for tool_call in result.tool_calls
        ],
        usage=(
            UsageResponse(
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                total_tokens=result.usage.total_tokens,
            )
            if result.usage is not None
            else None
        ),
        error=(
            RunErrorResponse(
                code=result.error.code,
                message=result.error.message,
                node_id=result.error.node_id,
            )
            if result.error is not None
            else None
        ),
    )
