"""One unit of worker work: take a job, execute it, acknowledge it."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from agentforge_engine import RunPayload, RunResult, RunStore, ToolRegistry, execute_run_job
from pydantic import ValidationError

SuccessHook = Callable[[RunResult, RunPayload], Awaitable[None]]
FinishHook = Callable[[RunPayload], Awaitable[None]]

logger = logging.getLogger("agentforge.worker")


async def process_next(
    store: RunStore,
    registry: ToolRegistry,
    *,
    timeout: int = 5,
    on_success: SuccessHook | None = None,
    on_finish: FinishHook | None = None,
) -> bool:
    """Process at most one job. Returns False when the queue stayed empty.

    The raw payload is acknowledged only after the run finished, so a crash
    leaves it in the processing list for the startup recovery step.
    """
    raw = await store.dequeue(timeout=timeout)
    if raw is None:
        return False

    try:
        payload = RunPayload.model_validate_json(raw)
    except ValidationError:
        logger.error("discarding a malformed job payload")
        await store.ack(raw)
        return True

    try:
        await execute_run_job(store, payload, registry=registry, on_success=on_success)
        logger.info("run %s finished", payload.run_id)
    except Exception:  # noqa: BLE001 - one bad job must not stop the worker
        logger.exception("run %s crashed outside the engine", payload.run_id)
    finally:
        if on_finish is not None:
            try:
                await on_finish(payload)
            except Exception:  # noqa: BLE001 - history must not fail the job
                logger.exception("could not persist history for run %s", payload.run_id)
        await store.ack(raw)
    return True
