"""Queued runs: start, inspect, cancel and stream events.

Runs execute in the worker. Events live in a Redis Stream per run, so a client
that connects late still receives the whole timeline, and a reconnect can resume
from `Last-Event-ID`. The worker also writes a parsed copy to Postgres, so history
survives the Redis TTL and can be replayed from `run_events`.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from agentforge_engine import (
    CompileError,
    ProviderNotConfigured,
    RunPayload,
    RunStore,
    compile_workflow,
    create_adapter,
)
from agentforge_schema import validate_workflow_graph
from fastapi import APIRouter, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.api.models import (
    CancelRunResponse,
    RunEventHistory,
    RunHistorySummary,
    RunStatusResponse,
    RunStepHistory,
    RunToolCallHistory,
    RunTraceResponse,
    StartRunRequest,
    StartRunResponse,
)
from app.core.redis import get_redis
from app.models.session import AgentSession
from app.models.version import WorkflowVersion
from app.models.workflow import Workflow
from app.services.tools import default_registry

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])

TERMINAL_STATUSES = {"succeeded", "failed", "cancelled"}
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


async def _resolve_source(
    request: StartRunRequest, session: AsyncSession
) -> tuple[dict[str, Any], str | None, str | None]:
    """Pick the graph to run: an ad-hoc graph, a pinned version, or the published one."""
    if request.graph is not None and (request.workflow_id or request.version_id):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "RUN_SOURCE_CONFLICT",
                "message": "Provide either a graph or a workflowId/versionId, not both",
            },
        )

    if request.version_id:
        version = await _load_version(session, request.version_id)
        if request.workflow_id and str(version.workflow_id) != request.workflow_id:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "VERSION_WORKFLOW_MISMATCH",
                    "message": "Version does not belong to the given workflow",
                },
            )
        return version.graph, str(version.workflow_id), str(version.id)

    if request.workflow_id:
        workflow = await _load_workflow(session, request.workflow_id)
        if workflow.published_version_id is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "NO_PUBLISHED_VERSION",
                    "message": "Workflow has no published version",
                },
            )
        published = await session.get(WorkflowVersion, workflow.published_version_id)
        if published is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "VERSION_NOT_FOUND", "message": "Workflow version not found"},
            )
        return published.graph, str(workflow.id), str(published.id)

    if request.graph is not None:
        return request.graph, None, None

    raise HTTPException(
        status_code=422,
        detail={
            "code": "RUN_SOURCE_REQUIRED",
            "message": "Provide a graph, a workflowId or a versionId",
        },
    )


async def _load_workflow(session: AsyncSession, workflow_id: str) -> Workflow:
    try:
        identifier = uuid.UUID(workflow_id)
    except ValueError as exc:
        raise _workflow_not_found() from exc
    workflow = await session.get(Workflow, identifier)
    if workflow is None:
        raise _workflow_not_found()
    return workflow


async def _load_version(session: AsyncSession, version_id: str) -> WorkflowVersion:
    try:
        identifier = uuid.UUID(version_id)
    except ValueError as exc:
        raise _version_not_found() from exc
    version = await session.get(WorkflowVersion, identifier)
    if version is None:
        raise _version_not_found()
    return version


def _workflow_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "WORKFLOW_NOT_FOUND", "message": "Workflow not found"},
    )


def _version_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "VERSION_NOT_FOUND", "message": "Workflow version not found"},
    )


async def _load_session(session: AsyncSession, session_id: str) -> AgentSession:
    try:
        identifier = uuid.UUID(session_id)
    except ValueError as exc:
        raise _session_not_found() from exc
    record = await session.get(AgentSession, identifier)
    if record is None:
        raise _session_not_found()
    return record


def _session_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "SESSION_NOT_FOUND", "message": "Session not found"},
    )


def _store() -> RunStore:
    return RunStore(get_redis())


def _invalid_workflow(issues: list[dict[str, Any]]) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={
            "code": "WORKFLOW_INVALID",
            "message": "Workflow document is invalid",
            "issues": issues,
        },
    )


async def _enforce_live_provider_rate_limit(http_request: Request, provider: str) -> None:
    if provider == "mock":
        return
    limit = int(os.environ.get("LIVE_RUN_RATE_LIMIT_PER_HOUR", "10"))
    if limit <= 0:
        return
    forwarded = http_request.headers.get("x-forwarded-for", "")
    client_ip = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (http_request.client.host if http_request.client else "unknown")
    )
    key = f"rl:live_run:{client_ip}"
    redis = get_redis()
    count = int(await redis.incr(key))
    if count == 1:
        await redis.expire(key, 3600)
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": (
                    f"Hourly live-model limit reached ({limit}/hour). Use mock or retry later."
                ),
            },
            headers={"Retry-After": "3600"},
        )


@router.post("", response_model=StartRunResponse, status_code=202)
async def start_run(
    request: StartRunRequest,
    http_request: Request,
    session: SessionDep,
) -> StartRunResponse:
    """Validate, compile and enqueue a run. Execution happens in the worker."""
    await _enforce_live_provider_rate_limit(http_request, request.provider)
    graph, workflow_id, version_id = await _resolve_source(request, session)

    validation = validate_workflow_graph(graph)
    if not validation.ok or validation.graph is None:
        raise _invalid_workflow(
            [issue.model_dump(by_alias=True, exclude_none=True) for issue in validation.issues]
        )

    try:
        compile_workflow(validation.graph, registry=default_registry())
    except CompileError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message, "nodeId": exc.node_id},
        ) from exc

    try:
        create_adapter(request.provider, model=request.model)
    except ProviderNotConfigured as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": str(exc)}
        ) from exc

    history: list[dict[str, str]] = []
    if request.session_id:
        record = await _load_session(session, request.session_id)
        for item in (record.state or {}).get("messages", [])[-20:]:
            role = item.get("role") if isinstance(item, dict) else None
            content = item.get("content") if isinstance(item, dict) else None
            if role in {"user", "assistant"} and isinstance(content, str) and content:
                history.append({"role": role, "content": content[:8_000]})

    run_id = uuid.uuid4().hex
    payload = RunPayload(
        run_id=run_id,
        graph=graph,
        input=request.input,
        provider=request.provider,
        model=request.model,
        session_id=request.session_id,
        history=history,
        workflow_id=workflow_id,
        version_id=version_id,
        approvals=request.approvals,
    )
    store = _store()
    await store.create_run(payload)
    await store.enqueue(payload)

    return StartRunResponse(
        run_id=run_id,
        status="queued",
        events_url=f"/api/v1/runs/{run_id}/events",
    )


RUN_COLUMNS = """
    id, status, provider, model, workflow_id::text AS workflow_id,
    version_id::text AS version_id, duration_ms, created_at, finished_at,
    (usage IS NOT NULL) AS usage_available,
    (usage->>'totalTokens')::int AS total_tokens,
    input::text AS input, output::text AS output, error::text AS error
"""


def _summary(row: Any) -> RunHistorySummary:
    return RunHistorySummary(
        run_id=row["id"],
        status=row["status"],
        provider=row["provider"],
        model=row["model"],
        workflow_id=row["workflow_id"],
        version_id=row["version_id"],
        duration_ms=row["duration_ms"],
        usage_available=row["usage_available"],
        total_tokens=row["total_tokens"],
        cost_usd=None,
        created_at=row["created_at"],
        finished_at=row["finished_at"],
    )


@router.get("", response_model=list[RunHistorySummary])
async def list_runs(
    session: SessionDep,
    workflow_id: Annotated[str | None, Query(alias="workflowId")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[RunHistorySummary]:
    if workflow_id is not None:
        try:
            uuid.UUID(workflow_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_WORKFLOW_ID", "message": "workflowId must be a UUID"},
            ) from exc
    if workflow_id is None:
        statement = text(f"SELECT {RUN_COLUMNS} FROM runs ORDER BY created_at DESC LIMIT :limit")
        parameters: dict[str, Any] = {"limit": limit}
    else:
        statement = text(
            f"""
            SELECT {RUN_COLUMNS} FROM runs
            WHERE workflow_id = CAST(:workflow_id AS uuid)
            ORDER BY created_at DESC LIMIT :limit
            """
        )
        parameters = {"workflow_id": workflow_id, "limit": limit}
    rows = (await session.execute(statement, parameters)).mappings()
    return [_summary(row) for row in rows]


@router.get("/{run_id}", response_model=RunStatusResponse)
async def get_run(run_id: str, session: SessionDep) -> RunStatusResponse:
    run = await _store().get_run(run_id)
    if run is not None:
        return RunStatusResponse.model_validate(run)
    row = (
        (
            await session.execute(
                text(
                    f"""
                SELECT {RUN_COLUMNS}, output AS output_json, error AS error_json
                FROM runs WHERE id = :run_id
                """
                ),
                {"run_id": run_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Run not found"}
        )
    return RunStatusResponse(
        run_id=row["id"],
        status=row["status"],
        provider=row["provider"],
        model=row["model"],
        workflow_id=row["workflow_id"],
        version_id=row["version_id"],
        output=json.loads(row["output"]) if row["output"] else None,
        error=json.loads(row["error"]) if row["error"] else None,
        created_at=row["created_at"].isoformat(),
        updated_at=(row["finished_at"] or row["created_at"]).isoformat(),
    )


@router.get("/{run_id}/trace", response_model=RunTraceResponse)
async def get_run_trace(run_id: str, session: SessionDep) -> RunTraceResponse:
    row = (
        (
            await session.execute(
                text(f"SELECT {RUN_COLUMNS} FROM runs WHERE id = :run_id"),
                {"run_id": run_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Run not found"}
        )

    steps = (
        await session.execute(
            text(
                """
                SELECT seq, node_id, node_type, status, started_at, duration_ms, summary,
                       error_code
                FROM run_steps WHERE run_id = :run_id ORDER BY seq
                """
            ),
            {"run_id": run_id},
        )
    ).mappings()
    tool_calls = (
        await session.execute(
            text(
                """
                SELECT seq, tool_name, status, duration_ms
                FROM run_tool_calls WHERE run_id = :run_id ORDER BY seq
                """
            ),
            {"run_id": run_id},
        )
    ).mappings()
    events = (
        await session.execute(
            text(
                """
                SELECT seq, type, at, payload::text AS payload
                FROM run_events WHERE run_id = :run_id ORDER BY seq
                """
            ),
            {"run_id": run_id},
        )
    ).mappings()

    return RunTraceResponse(
        run=_summary(row),
        input=json.loads(row["input"]) if row["input"] else {},
        output=json.loads(row["output"]) if row["output"] else None,
        error=json.loads(row["error"]) if row["error"] else None,
        steps=[RunStepHistory.model_validate(dict(step)) for step in steps],
        tool_calls=[RunToolCallHistory.model_validate(dict(call)) for call in tool_calls],
        events=[
            RunEventHistory(
                seq=event["seq"],
                type=event["type"],
                at=event["at"],
                payload=json.loads(event["payload"]),
            )
            for event in events
        ],
    )


@router.post("/{run_id}/cancel", response_model=CancelRunResponse)
async def cancel_run(run_id: str) -> CancelRunResponse:
    store = _store()
    run = await store.get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Run not found"}
        )
    if run["status"] not in ("queued", "running"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "RUN_NOT_CANCELLABLE",
                "message": f"Run is already {run['status']}",
            },
        )
    await store.request_cancel(run_id)
    return CancelRunResponse(run_id=run_id, status="cancelling")


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    session: SessionDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Server-Sent Events for one run, replayed from the beginning by default."""
    store = _store()
    run = await store.get_run(run_id)
    if run is None:
        persisted = (
            await session.execute(
                text(
                    "SELECT seq, payload::text AS payload FROM run_events "
                    "WHERE run_id = :run_id ORDER BY seq"
                ),
                {"run_id": run_id},
            )
        ).mappings()
        events = [(row["seq"], json.loads(row["payload"])) for row in persisted]
        if not events:
            raise HTTPException(
                status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "Run not found"}
            )

        async def replay() -> AsyncIterator[str]:
            for seq, data in events:
                yield f"id: {seq + 1}\ndata: {json.dumps(data, default=str)}\n\n"

        return StreamingResponse(replay(), media_type="text/event-stream", headers=SSE_HEADERS)

    async def event_source() -> AsyncIterator[str]:
        last = last_event_id or "0"
        while True:
            if await request.is_disconnected():
                return
            entries = await store.read_events(run_id, last_id=last, block_ms=1000)
            for entry_id, data in entries:
                last = entry_id
                yield f"id: {entry_id}\ndata: {json.dumps(data, default=str)}\n\n"
                if data.get("type") == "done":
                    return
            if not entries:
                current = await store.get_run(run_id)
                if current is None or current["status"] in TERMINAL_STATUSES:
                    return

    return StreamingResponse(event_source(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.websocket("/{run_id}/ws")
async def stream_run_ws(
    websocket: WebSocket,
    run_id: str,
    session: SessionDep,
    last_event_id: Annotated[str | None, Query(alias="lastEventId")] = None,
) -> None:
    """WebSocket stream for one run, supporting lastEventId reconnect."""
    await websocket.accept()
    store = _store()
    run = await store.get_run(run_id)
    if run is None:
        persisted = (
            await session.execute(
                text(
                    "SELECT seq, payload::text AS payload "
                    "FROM run_events WHERE run_id = :run_id ORDER BY seq"
                ),
                {"run_id": run_id},
            )
        ).mappings()
        events = [(row["seq"], json.loads(row["payload"])) for row in persisted]
        if not events:
            await websocket.send_json({"type": "error", "code": "RUN_NOT_FOUND"})
            await websocket.close(code=1008)
            return
        after_seq = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else 0
        for seq, data in events:
            if seq + 1 > after_seq:
                await websocket.send_json(data)
        await websocket.close()
        return

    last = last_event_id or "0-0"
    try:
        while True:
            entries = await store.read_events(run_id, last_id=last, block_ms=1000)
            for entry_id, data in entries:
                last = entry_id
                await websocket.send_json(data)
                if data.get("type") == "done":
                    await websocket.close()
                    return
    except WebSocketDisconnect:
        return
