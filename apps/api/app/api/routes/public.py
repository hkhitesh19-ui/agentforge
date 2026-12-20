"""Public invocation of a published workflow with an API key."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from agentforge_engine import CompileError, RunPayload, RunStore, compile_workflow
from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep
from app.api.models import PublicRunRequest, StartRunResponse
from app.api.validation import ensure_valid_graph
from app.core.redis import get_redis
from app.models.version import ApiKey, WorkflowVersion
from app.models.workflow import Workflow
from app.services.api_keys import hash_key
from app.services.rate_limit import hit
from app.services.tools import default_registry

router = APIRouter(prefix="/api/v1/public", tags=["public"])

PUBLIC_RATE_LIMIT = 30


@router.post("/runs", response_model=StartRunResponse, status_code=202)
async def public_run(
    request: PublicRunRequest,
    session: SessionDep,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> StartRunResponse:
    api_key = await _authenticate(session, x_api_key)
    allowed, _ = await hit(get_redis(), f"key:{api_key.id}", PUBLIC_RATE_LIMIT)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": f"More than {PUBLIC_RATE_LIMIT} requests per minute",
            },
            headers={"Retry-After": "60"},
        )

    workflow = await _published_workflow(session, request.workflow_id)
    version = await session.get(WorkflowVersion, workflow.published_version_id)
    if version is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PUBLISHED_VERSION", "message": "Workflow has no published version"},
        )

    validated = ensure_valid_graph(version.graph)
    graph = validated.model_dump(by_alias=True)
    try:
        compile_workflow(validated, registry=default_registry())
    except CompileError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message, "nodeId": exc.node_id},
        ) from exc

    api_key.last_used_at = datetime.now(UTC)
    await session.commit()

    run_id = uuid.uuid4().hex
    payload = RunPayload(
        run_id=run_id,
        graph=graph,
        input=request.input,
        provider="mock",
        workflow_id=str(workflow.id),
        version_id=str(version.id),
    )
    store = RunStore(get_redis())
    await store.create_run(payload)
    await store.enqueue(payload)

    return StartRunResponse(
        run_id=run_id,
        status="queued",
        events_url=f"/api/v1/runs/{run_id}/events",
    )


async def _authenticate(session: SessionDep, raw_key: str | None) -> ApiKey:
    if not raw_key:
        raise HTTPException(
            status_code=401,
            detail={"code": "API_KEY_REQUIRED", "message": "X-API-Key header is required"},
        )
    record = (
        await session.execute(select(ApiKey).where(ApiKey.key_hash == hash_key(raw_key)))
    ).scalar_one_or_none()
    if record is None or record.revoked_at is not None:
        raise HTTPException(
            status_code=401,
            detail={"code": "API_KEY_INVALID", "message": "API key is invalid or revoked"},
        )
    return record


async def _published_workflow(session: SessionDep, workflow_id: str) -> Workflow:
    try:
        identifier = uuid.UUID(workflow_id)
    except ValueError as exc:
        raise _workflow_not_found() from exc
    workflow = await session.get(Workflow, identifier)
    if workflow is None:
        raise _workflow_not_found()
    if workflow.published_version_id is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PUBLISHED_VERSION", "message": "Workflow has no published version"},
        )
    return workflow


def _workflow_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "WORKFLOW_NOT_FOUND", "message": "Workflow not found"},
    )
