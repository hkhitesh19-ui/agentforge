"""Run a dataset against a workflow version and score each case.

Evaluation runs execute inline, with the mock provider by default. They are
meant for small deterministic datasets (max 25 cases) where immediate feedback
matters more than queue throughput. A real provider can be selected, but then
the run costs money and the judge is the only extra check that becomes available.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime

from agentforge_engine import (
    CompileError,
    LlmAdapter,
    ProviderNotConfigured,
    RunResult,
    compile_workflow,
    create_adapter,
    evaluate_case,
)
from agentforge_engine.evaluation import Judge
from agentforge_engine.llm import ChatMessage
from agentforge_schema import validate_workflow_graph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationResult,
    EvaluationRun,
)
from app.models.version import WorkflowVersion
from app.models.workflow import Workflow
from app.services.tools import default_registry

MAX_CASES = 25
CASE_TIMEOUT_SECONDS = 30.0
PREVIEW_CHARS = 400


class EvaluationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def build_judge(provider: str) -> Judge | None:
    """Return a judge only when a real provider is configured; never fake one."""
    if provider == "mock":
        return None
    try:
        adapter: LlmAdapter = create_adapter(provider)
    except ProviderNotConfigured:
        return None

    async def judge(criteria: str, text: str) -> tuple[bool, str]:
        response = await adapter.complete(
            [
                ChatMessage(
                    role="system",
                    content=(
                        'Grade the answer. Reply with JSON only: {"pass": true|false, '
                        '"reason": "one short sentence"}.'
                    ),
                ),
                ChatMessage(role="user", content=f"Criteria: {criteria}\n\nAnswer:\n{text}"),
            ],
            max_tokens=200,
        )
        raw = (response.content or "").strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return False, f"judge returned non-JSON: {raw[:120]}"
        passed = bool(parsed.get("pass"))
        return passed, str(parsed.get("reason", ""))[:200]

    return judge


async def dataset_cases(session: AsyncSession, dataset_id: uuid.UUID) -> list[EvaluationCase]:
    return list(
        (
            await session.execute(
                select(EvaluationCase)
                .where(EvaluationCase.dataset_id == dataset_id)
                .order_by(EvaluationCase.position)
            )
        ).scalars()
    )


async def run_evaluation(
    session: AsyncSession,
    *,
    dataset: EvaluationDataset,
    workflow: Workflow,
    version: WorkflowVersion | None,
    provider: str,
) -> EvaluationRun:
    cases = await dataset_cases(session, dataset.id)
    if not cases:
        raise EvaluationError("DATASET_EMPTY", "Dataset has no cases")
    if len(cases) > MAX_CASES:
        raise EvaluationError("DATASET_TOO_LARGE", f"Datasets are limited to {MAX_CASES} cases")

    graph = version.graph if version is not None else workflow.graph
    validation = validate_workflow_graph(graph)
    if not validation.ok or validation.graph is None:
        raise EvaluationError("WORKFLOW_INVALID", "Workflow graph failed validation")

    try:
        adapter = create_adapter(provider)
    except ProviderNotConfigured as exc:
        raise EvaluationError("PROVIDER_NOT_CONFIGURED", str(exc)) from exc

    try:
        compiled = compile_workflow(validation.graph, registry=default_registry())
    except CompileError as exc:
        raise EvaluationError(exc.code, exc.message) from exc

    run = EvaluationRun(
        dataset_id=dataset.id,
        workflow_id=workflow.id,
        version_id=version.id if version else None,
        version_number=version.version_number if version else None,
        provider=provider,
        status="running",
        summary={},
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)

    judge = build_judge(provider)
    results: list[EvaluationResult] = []
    passed = failed = errored = 0

    for case in cases:
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(
                compiled.run(case.input, adapter), timeout=CASE_TIMEOUT_SECONDS
            )
            duration_ms = int((time.perf_counter() - started) * 1000)
            status, score, checks = await evaluate_case(
                case.expected, result, duration_ms=duration_ms, judge=judge
            )
            output = json.loads(json.dumps(result.output, default=str))
            error = (
                {"code": result.error.code, "message": result.error.message}
                if result.error is not None
                else None
            )
            preview = _preview(result)
        except TimeoutError:
            duration_ms = int((time.perf_counter() - started) * 1000)
            status, score, checks = "error", 0.0, []
            output = None
            error = {
                "code": "EVALUATION_TIMEOUT",
                "message": f"Case exceeded {CASE_TIMEOUT_SECONDS:.0f} s",
            }
            preview = None
        except Exception as exc:  # noqa: BLE001 - one bad case must not abort the run
            duration_ms = int((time.perf_counter() - started) * 1000)
            status, score, checks = "error", 0.0, []
            output = None
            error = {"code": "EVALUATION_ERROR", "message": type(exc).__name__}
            preview = None

        if status == "passed":
            passed += 1
        elif status == "failed":
            failed += 1
        else:
            errored += 1

        results.append(
            EvaluationResult(
                evaluation_run_id=run.id,
                case_id=case.id,
                status=status,
                score=score,
                checks=[
                    {
                        "name": check.name,
                        "passed": check.passed,
                        "detail": check.detail,
                        "skipped": check.skipped,
                    }
                    for check in checks
                ],
                output=output,
                error=error,
                duration_ms=duration_ms,
                answer_preview=preview,
            )
        )

    session.add_all(results)
    total = len(cases)
    run.status = "completed"
    run.summary = {
        "total": total,
        "passed": passed,
        "failed": failed,
        "errored": errored,
        "score": round(passed / total, 4) if total else 0.0,
        "judge": "configured" if judge is not None else "unavailable",
        "versionNumber": run.version_number,
        "provider": provider,
    }
    run.finished_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(run)
    return run


def _preview(result: RunResult) -> str:
    text = json.dumps(result.output, sort_keys=True, default=str)
    return text[:PREVIEW_CHARS]
