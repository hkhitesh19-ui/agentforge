"""Saved workflows, immutable versions, publishing and rollback."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep
from app.api.models import (
    GraphDiff,
    PublishResponse,
    RollbackRequest,
    WorkflowCreateRequest,
    WorkflowDetail,
    WorkflowSummary,
    WorkflowUpdateRequest,
    WorkflowVersionDetail,
    WorkflowVersionSummary,
)
from app.api.validation import ensure_valid_graph
from app.models.version import WorkflowVersion
from app.models.workflow import Workflow
from app.services.versioning import diff_graphs, publish, version_by_number

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


async def _load(session: SessionDep, workflow_id: str) -> Workflow:
    try:
        identifier = uuid.UUID(workflow_id)
    except ValueError as exc:
        raise _workflow_not_found() from exc
    workflow = await session.get(Workflow, identifier)
    if workflow is None:
        raise _workflow_not_found()
    return workflow


async def _versions(session: SessionDep, workflow_id: uuid.UUID) -> list[WorkflowVersion]:
    rows = await session.execute(
        select(WorkflowVersion)
        .where(WorkflowVersion.workflow_id == workflow_id)
        .order_by(WorkflowVersion.version_number.desc())
    )
    return list(rows.scalars())


def _summary(version: WorkflowVersion) -> WorkflowVersionSummary:
    return WorkflowVersionSummary(
        version=version.version_number,
        created_at=version.created_at,
        node_count=len(version.graph.get("nodes", [])),
    )


async def _detail(session: SessionDep, workflow: Workflow) -> WorkflowDetail:
    versions = await _versions(session, workflow.id)
    published = next(
        (item.version_number for item in versions if item.id == workflow.published_version_id),
        None,
    )
    return WorkflowDetail(
        id=str(workflow.id),
        name=workflow.name,
        graph=workflow.graph,
        published_version=published,
        versions=[_summary(item) for item in versions],
        updated_at=workflow.updated_at,
    )


@router.post("", response_model=WorkflowDetail, status_code=201)
async def create_workflow(request: WorkflowCreateRequest, session: SessionDep) -> WorkflowDetail:
    graph = ensure_valid_graph(request.graph).model_dump(by_alias=True)
    workflow = Workflow(name=request.name, description=request.description, graph=graph)
    session.add(workflow)
    await session.commit()
    await session.refresh(workflow)
    return await _detail(session, workflow)


@router.get("", response_model=list[WorkflowSummary])
async def list_workflows(session: SessionDep) -> list[WorkflowSummary]:
    workflows = list(
        (
            await session.execute(select(Workflow).order_by(Workflow.updated_at.desc()).limit(50))
        ).scalars()
    )
    if not workflows:
        return []

    versions = list(
        (
            await session.execute(
                select(WorkflowVersion).where(
                    WorkflowVersion.workflow_id.in_([item.id for item in workflows])
                )
            )
        ).scalars()
    )
    by_workflow: dict[uuid.UUID, list[WorkflowVersion]] = {}
    for version in versions:
        by_workflow.setdefault(version.workflow_id, []).append(version)

    summaries: list[WorkflowSummary] = []
    for workflow in workflows:
        items = by_workflow.get(workflow.id, [])
        published = next(
            (item.version_number for item in items if item.id == workflow.published_version_id),
            None,
        )
        summaries.append(
            WorkflowSummary(
                id=str(workflow.id),
                name=workflow.name,
                published_version=published,
                version_count=len(items),
                updated_at=workflow.updated_at,
            )
        )
    return summaries


@router.get("/{workflow_id}", response_model=WorkflowDetail)
async def get_workflow(workflow_id: str, session: SessionDep) -> WorkflowDetail:
    return await _detail(session, await _load(session, workflow_id))


@router.put("/{workflow_id}", response_model=WorkflowDetail)
async def update_workflow(
    workflow_id: str, request: WorkflowUpdateRequest, session: SessionDep
) -> WorkflowDetail:
    workflow = await _load(session, workflow_id)
    if request.name is not None:
        workflow.name = request.name
    if request.description is not None:
        workflow.description = request.description
    if request.graph is not None:
        workflow.graph = ensure_valid_graph(request.graph).model_dump(by_alias=True)
    await session.commit()
    await session.refresh(workflow)
    return await _detail(session, workflow)


@router.delete("/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: str, session: SessionDep) -> None:
    workflow = await _load(session, workflow_id)
    await session.delete(workflow)
    await session.commit()


@router.post("/{workflow_id}/publish", response_model=PublishResponse)
async def publish_workflow(workflow_id: str, session: SessionDep) -> PublishResponse:
    workflow = await _load(session, workflow_id)
    ensure_valid_graph(workflow.graph)
    version, created = await publish(session, workflow)
    return PublishResponse(
        version=version.version_number,
        created=created,
        published_version=version.version_number,
    )


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionSummary])
async def list_versions(workflow_id: str, session: SessionDep) -> list[WorkflowVersionSummary]:
    workflow = await _load(session, workflow_id)
    return [_summary(item) for item in await _versions(session, workflow.id)]


@router.get("/{workflow_id}/versions/{version_number}", response_model=WorkflowVersionDetail)
async def get_version(
    workflow_id: str, version_number: int, session: SessionDep
) -> WorkflowVersionDetail:
    workflow = await _load(session, workflow_id)
    version = await version_by_number(session, workflow.id, version_number)
    if version is None:
        raise _version_not_found()
    return WorkflowVersionDetail(**_summary(version).model_dump(), graph=version.graph)


@router.post("/{workflow_id}/rollback", response_model=WorkflowDetail)
async def rollback(
    workflow_id: str, request: RollbackRequest, session: SessionDep
) -> WorkflowDetail:
    workflow = await _load(session, workflow_id)
    version = await version_by_number(session, workflow.id, request.version)
    if version is None:
        raise _version_not_found()
    workflow.published_version_id = version.id
    await session.commit()
    await session.refresh(workflow)
    return await _detail(session, workflow)


@router.get("/{workflow_id}/versions/{left}/compare/{right}", response_model=GraphDiff)
async def compare_versions(
    workflow_id: str, left: int, right: int, session: SessionDep
) -> GraphDiff:
    workflow = await _load(session, workflow_id)
    before = await version_by_number(session, workflow.id, left)
    after = await version_by_number(session, workflow.id, right)
    if before is None or after is None:
        raise _version_not_found()
    return GraphDiff(from_version=left, to_version=right, **diff_graphs(before.graph, after.graph))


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
