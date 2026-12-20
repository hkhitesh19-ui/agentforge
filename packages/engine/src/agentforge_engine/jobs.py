"""Execute one queued run and publish typed events.

The worker and the tests both call `execute_run_job`. It never raises for
workflow-level problems: every failure becomes an `error` event followed by a
`done` event and a final status, so a subscriber always terminates cleanly.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from agentforge_schema import validate_workflow_graph

from agentforge_engine.compiler import CompileError, RunResult, compile_workflow
from agentforge_engine.events import EngineEvent, redact_text
from agentforge_engine.llm import ChatMessage, ProviderNotConfigured, create_adapter
from agentforge_engine.queue import RunPayload, RunStatus, RunStore
from agentforge_engine.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

SuccessHook = Callable[[RunResult, RunPayload], Awaitable[None]]


def _now() -> str:
    return datetime.now(UTC).isoformat()


class RunEventWriter:
    """Adds run identity and a monotonic sequence number to engine events."""

    def __init__(self, store: RunStore, run_id: str) -> None:
        self._store = store
        self._run_id = run_id
        self._seq = 0

    async def emit(self, event: dict[str, Any]) -> None:
        self._seq += 1
        payload = {"runId": self._run_id, "seq": self._seq, "at": _now(), **event}
        await self._store.append_event(self._run_id, payload)

    async def engine_event(self, event: EngineEvent) -> None:
        await self.emit(event.as_dict())


async def execute_run_job(
    store: RunStore,
    payload: RunPayload,
    *,
    registry: ToolRegistry,
    on_success: SuccessHook | None = None,
) -> RunResult | None:
    run_id = payload.run_id
    writer = RunEventWriter(store, run_id)
    await store.set_status(run_id, "running")

    async def should_cancel() -> bool:
        return await store.is_cancelled(run_id)

    async def fail(
        code: str,
        message: str,
        *,
        node_id: str | None = None,
        issues: list[dict[str, Any]] | None = None,
        status: RunStatus = "failed",
    ) -> None:
        safe_message = redact_text(message)
        error: dict[str, Any] = {"code": code, "message": safe_message}
        event: dict[str, Any] = {"type": "error", "code": code, "message": safe_message}
        if node_id is not None:
            error["nodeId"] = node_id
            event["nodeId"] = node_id
        if issues:
            event["issues"] = issues
        await writer.emit(event)
        await writer.emit(
            {
                "type": "done",
                "status": status,
                "output": None,
                "usage": None,
                "error": {"code": code, "message": safe_message},
            }
        )
        await store.set_status(run_id, status, error=error)

    if await should_cancel():
        await fail("CANCELLED", "Run was cancelled before it started", status="cancelled")
        return None

    try:
        adapter = create_adapter(payload.provider, model=payload.model)
    except ProviderNotConfigured as exc:
        await fail(exc.code, str(exc))
        return None

    validation = validate_workflow_graph(payload.graph)
    if not validation.ok or validation.graph is None:
        issues = [
            issue.model_dump(by_alias=True, exclude_none=True) for issue in validation.issues[:10]
        ]
        await fail("WORKFLOW_INVALID", "Workflow document is invalid", issues=issues)
        return None

    try:
        compiled = compile_workflow(validation.graph, registry=registry)
    except CompileError as exc:
        await fail(exc.code, exc.message, node_id=exc.node_id)
        return None

    try:
        result = await compiled.run(
            payload.input,
            adapter,
            on_event=writer.engine_event,
            should_cancel=should_cancel,
            approvals=frozenset(payload.approvals),
            initial_messages=[
                ChatMessage(role=item.role, content=item.content) for item in payload.history
            ],
        )
    except Exception as exc:  # noqa: BLE001 - a crashed job must still close its stream
        logger.exception("run %s crashed unexpectedly", run_id)
        await fail("INTERNAL_ERROR", f"Unexpected error: {type(exc).__name__}")
        return None

    await _finish(store, writer, run_id, result)
    if on_success is not None and result.status == "succeeded":
        try:
            await on_success(result, payload)
        except Exception:  # noqa: BLE001 - a post-run hook must not fail the run
            logger.exception("post-run hook failed for run %s", run_id)
    return result


async def _finish(store: RunStore, writer: RunEventWriter, run_id: str, result: RunResult) -> None:
    usage = None
    if result.usage is not None:
        usage = {
            "promptTokens": result.usage.prompt_tokens,
            "completionTokens": result.usage.completion_tokens,
            "totalTokens": result.usage.total_tokens,
        }

    error: dict[str, Any] | None = None
    if result.error is not None:
        safe_message = redact_text(result.error.message)
        error = {"code": result.error.code, "message": safe_message}
        event: dict[str, Any] = {
            "type": "error",
            "code": result.error.code,
            "message": safe_message,
        }
        if result.error.node_id is not None:
            error["nodeId"] = result.error.node_id
            event["nodeId"] = result.error.node_id
        await writer.emit(event)

    if result.status == "succeeded":
        status: RunStatus = "succeeded"
    elif result.error is not None and result.error.code == "CANCELLED":
        status = "cancelled"
    else:
        status = "failed"

    await writer.emit(
        {
            "type": "done",
            "status": status,
            "output": result.output,
            "usage": usage,
            "error": error,
        }
    )
    await store.set_status(run_id, status, output=result.output, error=error, usage=usage)
