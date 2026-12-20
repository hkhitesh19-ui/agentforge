"""Worker entrypoint: consume queued runs and execute them.

Single-worker design: jobs move from the queue list to a processing list and are
acknowledged when the run ends. On startup, anything left in the processing list
is requeued, which gives at-least-once delivery across restarts. Multiple workers
would need per-worker processing lists and are not supported yet.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from functools import partial

from agentforge_engine import RunStore, build_default_registry
from agentforge_engine.documents import make_document_search
from redis.asyncio import Redis

from worker.db import SessionFactory
from worker.history import record_run_history
from worker.jobs import process_next
from worker.redact import redact_url
from worker.sessions import record_session_turn
from worker.settings import WorkerSettings

logger = logging.getLogger("agentforge.worker")


async def run() -> None:
    settings = WorkerSettings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    client = Redis.from_url(settings.redis_url)
    await client.ping()
    logger.info("connected to redis at %s", redact_url(settings.redis_url))

    store = RunStore(client)
    registry = build_default_registry(docs_search=make_document_search(SessionFactory))
    on_success = partial(record_session_turn, SessionFactory)
    on_finish = partial(record_run_history, SessionFactory, store)

    recovered = await store.requeue_processing()
    if recovered:
        logger.warning("requeued %s job(s) left in the processing list", recovered)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    logger.info("worker ready; polling for runs")
    try:
        while not stop.is_set():
            await process_next(
                store,
                registry,
                timeout=settings.poll_timeout_seconds,
                on_success=on_success,
                on_finish=on_finish,
            )
    finally:
        await client.aclose()
        logger.info("worker stopped")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
