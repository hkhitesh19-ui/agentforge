"""Evaluation datasets and runs.

Datasets belong to a workflow. A run scores every case with deterministic checks
and stores per-check details, so a comparison can explain a regression instead of
only reporting a lower number.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.api.models import (
    CompareCaseResponse,
    CompareEvaluationsResponse,
    CreateDatasetRequest,
    DatasetDetail,
    DatasetSummary,
    EvaluationCaseResponse,
    EvaluationCaseResultResponse,
    EvaluationCheckResponse,
    EvaluationRunDetail,
    EvaluationRunSummary,
    StartEvaluationRequest,
)
from app.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationResult,
    EvaluationRun,
)
from app.models.version import WorkflowVersion
from app.models.workflow import Workflow
from app.services.evaluations import EvaluationError, run_evaluation

router = APIRouter(prefix="/api/v1", tags=["evaluations"])


def _dataset_summary(dataset: EvaluationDataset, case_count: int) -> DatasetSummary:
    return DatasetSummary(
        id=str(dataset.id),
        workflow_id=str(dataset.workflow_id),
        name=dataset.name,
        case_count=case_count,
        created_at=dataset.created_at,
    )


async def _load_workflow(session: AsyncSession, workflow_id: str) -> Workflow:
    try:
        parsed = uuid.UUID(workflow_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown workflow"}
        ) from exc
    workflow = await session.get(Workflow, parsed)
    if workflow is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown workflow"}
        )
    return workflow


async def _load_dataset(session: AsyncSession, dataset_id: str) -> EvaluationDataset:
    try:
        parsed = uuid.UUID(dataset_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown dataset"}
        ) from exc
    dataset = await session.get(EvaluationDataset, parsed)
    if dataset is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown dataset"}
        )
    return dataset


def _run_summary(run: EvaluationRun) -> EvaluationRunSummary:
    return EvaluationRunSummary(
        id=str(run.id),
        dataset_id=str(run.dataset_id),
        workflow_id=str(run.workflow_id),
        version_id=str(run.version_id) if run.version_id else None,
        version_number=run.version_number,
        provider=run.provider,
        status=run.status,
        summary=run.summary,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


async def _case_names(session: AsyncSession, dataset_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = (
        await session.execute(
            select(EvaluationCase.id, EvaluationCase.name).where(
                EvaluationCase.dataset_id == dataset_id
            )
        )
    ).all()
    return {row.id: row.name for row in rows}


async def _run_detail(session: AsyncSession, run: EvaluationRun) -> EvaluationRunDetail:
    names = await _case_names(session, run.dataset_id)
    stored = list(
        (
            await session.execute(
                select(EvaluationResult).where(EvaluationResult.evaluation_run_id == run.id)
            )
        ).scalars()
    )
    order = {case_id: index for index, case_id in enumerate(names)}
    results = sorted(stored, key=lambda item: order.get(item.case_id, 0))
    return EvaluationRunDetail(
        **_run_summary(run).model_dump(),
        results=[
            EvaluationCaseResultResponse(
                case_id=str(result.case_id),
                case_name=names.get(result.case_id, "unknown case"),
                status=result.status,
                score=result.score,
                checks=[EvaluationCheckResponse(**check) for check in result.checks],
                output=result.output,
                error=result.error,
                duration_ms=result.duration_ms,
                answer_preview=result.answer_preview,
            )
            for result in results
        ],
    )


@router.post("/workflows/{workflow_id}/datasets", response_model=DatasetDetail, status_code=201)
async def create_dataset(
    workflow_id: str, request: CreateDatasetRequest, session: SessionDep
) -> DatasetDetail:
    workflow = await _load_workflow(session, workflow_id)
    dataset = EvaluationDataset(workflow_id=workflow.id, name=request.name)
    session.add(dataset)
    await session.flush()
    cases = [
        EvaluationCase(
            dataset_id=dataset.id,
            name=case.name,
            input=case.input,
            expected=case.expected,
            position=index,
        )
        for index, case in enumerate(request.cases)
    ]
    session.add_all(cases)
    await session.commit()
    await session.refresh(dataset)
    return DatasetDetail(
        **_dataset_summary(dataset, len(cases)).model_dump(),
        cases=[
            EvaluationCaseResponse(
                id=str(case.id), name=case.name, input=case.input, expected=case.expected
            )
            for case in cases
        ],
    )


@router.get("/workflows/{workflow_id}/datasets", response_model=list[DatasetSummary])
async def list_datasets(workflow_id: str, session: SessionDep) -> list[DatasetSummary]:
    workflow = await _load_workflow(session, workflow_id)
    datasets = (
        await session.execute(
            select(EvaluationDataset)
            .where(EvaluationDataset.workflow_id == workflow.id)
            .order_by(EvaluationDataset.created_at.desc())
        )
    ).scalars()
    summaries = []
    for dataset in datasets:
        count = len(
            (
                await session.execute(
                    select(EvaluationCase.id).where(EvaluationCase.dataset_id == dataset.id)
                )
            ).all()
        )
        summaries.append(_dataset_summary(dataset, count))
    return summaries


@router.get("/datasets/{dataset_id}", response_model=DatasetDetail)
async def get_dataset(dataset_id: str, session: SessionDep) -> DatasetDetail:
    dataset = await _load_dataset(session, dataset_id)
    cases = (
        await session.execute(
            select(EvaluationCase)
            .where(EvaluationCase.dataset_id == dataset.id)
            .order_by(EvaluationCase.position)
        )
    ).scalars()
    case_list = list(cases)
    return DatasetDetail(
        **_dataset_summary(dataset, len(case_list)).model_dump(),
        cases=[
            EvaluationCaseResponse(
                id=str(case.id), name=case.name, input=case.input, expected=case.expected
            )
            for case in case_list
        ],
    )


@router.post("/datasets/{dataset_id}/runs", response_model=EvaluationRunDetail)
async def start_evaluation(
    dataset_id: str, request: StartEvaluationRequest, session: SessionDep
) -> EvaluationRunDetail:
    dataset = await _load_dataset(session, dataset_id)
    workflow = await session.get(Workflow, dataset.workflow_id)
    if workflow is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown workflow"}
        )

    version: WorkflowVersion | None = None
    if request.version_id:
        try:
            version = await session.get(WorkflowVersion, uuid.UUID(request.version_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown version"}
            ) from exc
        if version is None or version.workflow_id != workflow.id:
            raise HTTPException(
                status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown version"}
            )
    elif workflow.published_version_id is not None:
        version = await session.get(WorkflowVersion, workflow.published_version_id)

    try:
        run = await run_evaluation(
            session, dataset=dataset, workflow=workflow, version=version, provider=request.provider
        )
    except EvaluationError as exc:
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": exc.message}
        ) from exc
    return await _run_detail(session, run)


@router.get("/datasets/{dataset_id}/runs", response_model=list[EvaluationRunSummary])
async def list_evaluations(dataset_id: str, session: SessionDep) -> list[EvaluationRunSummary]:
    dataset = await _load_dataset(session, dataset_id)
    runs = (
        await session.execute(
            select(EvaluationRun)
            .where(EvaluationRun.dataset_id == dataset.id)
            .order_by(EvaluationRun.created_at.desc())
            .limit(50)
        )
    ).scalars()
    return [_run_summary(run) for run in runs]


@router.get("/evaluation-runs/{run_id}", response_model=EvaluationRunDetail)
async def get_evaluation(run_id: str, session: SessionDep) -> EvaluationRunDetail:
    try:
        run = await session.get(EvaluationRun, uuid.UUID(run_id))
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown evaluation"}
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown evaluation"}
        )
    return await _run_detail(session, run)


@router.get("/evaluations/compare", response_model=CompareEvaluationsResponse)
async def compare_evaluations(
    left: str, right: str, session: SessionDep
) -> CompareEvaluationsResponse:
    try:
        left_run = await session.get(EvaluationRun, uuid.UUID(left))
        right_run = await session.get(EvaluationRun, uuid.UUID(right))
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown evaluation"}
        ) from exc
    if left_run is None or right_run is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": "Unknown evaluation"}
        )
    if left_run.dataset_id != right_run.dataset_id:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DATASET_MISMATCH",
                "message": "Both evaluations must belong to the same dataset",
            },
        )

    left_results = {
        result.case_id: result
        for result in (
            await session.execute(
                select(EvaluationResult).where(EvaluationResult.evaluation_run_id == left_run.id)
            )
        ).scalars()
    }
    right_results = {
        result.case_id: result
        for result in (
            await session.execute(
                select(EvaluationResult).where(EvaluationResult.evaluation_run_id == right_run.id)
            )
        ).scalars()
    }
    names = await _case_names(session, left_run.dataset_id)
    cases = []
    for case_id, left_result in left_results.items():
        right_result = right_results.get(case_id)
        cases.append(
            CompareCaseResponse(
                case_id=str(case_id),
                case_name=names.get(case_id, "unknown case"),
                left_status=left_result.status,
                left_score=left_result.score,
                right_status=right_result.status if right_result else "missing",
                right_score=right_result.score if right_result else 0.0,
            )
        )
    left_score = float(left_run.summary.get("score", 0.0))
    right_score = float(right_run.summary.get("score", 0.0))
    return CompareEvaluationsResponse(
        left=_run_summary(left_run),
        right=_run_summary(right_run),
        score_delta=round(right_score - left_score, 4),
        cases=cases,
    )
