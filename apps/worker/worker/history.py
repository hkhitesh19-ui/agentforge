"""Persist a finished run's trace to Postgres.

Runs are read back from Redis after execution rather than plumbed through the
engine, so the persisted copy is built from the same events the UI streamed.
"""

from __future__ import annotations

import logging

from agentforge_engine import RunPayload, RunStore, persist_run_history
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger("agentforge.worker")


async def record_run_history(
    session_factory: async_sessionmaker[AsyncSession],
    store: RunStore,
    payload: RunPayload,
) -> None:
    run = await store.get_run(payload.run_id)
    if run is None:
        logger.warning("no run state to persist for %s", payload.run_id)
        return
    entries = await store.read_events(payload.run_id, block_ms=1)
    events = [data for _, data in entries]
    await persist_run_history(session_factory, run=run, events=events, payload=payload)
