import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from agentforge_engine import RunPayload, RunStore, build_demo_registry
from agentforge_engine.queue import PROCESSING_KEY, QUEUE_KEY, cancel_key, events_key, run_key
from redis.asyncio import Redis

from worker.jobs import process_next

LINEAR = {
    "schemaVersion": "1",
    "name": "Worker test workflow",
    "nodes": [
        {"id": "start", "type": "start"},
        {"id": "answer", "type": "llm"},
        {"id": "end", "type": "end", "config": {"outputKey": "text"}},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "answer"},
        {"id": "e2", "source": "answer", "target": "end"},
    ],
}


@pytest.fixture
async def redis_client() -> AsyncIterator[Any]:
    client = Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    try:
        await client.ping()
    except Exception:  # noqa: BLE001 - environment without Redis
        await client.aclose()
        pytest.skip("Redis is not available")
    await client.delete(QUEUE_KEY, PROCESSING_KEY)
    yield client
    await client.delete(QUEUE_KEY, PROCESSING_KEY)
    await client.aclose()


async def test_process_next_returns_false_on_an_empty_queue(redis_client: Any) -> None:
    store = RunStore(redis_client)

    processed = await process_next(store, build_demo_registry(), timeout=1)

    assert processed is False


async def test_process_next_runs_a_job_and_acknowledges_it(redis_client: Any) -> None:
    store = RunStore(redis_client)
    payload = RunPayload(run_id=f"test-{uuid.uuid4().hex}", graph=LINEAR, input={})
    await store.create_run(payload)
    await store.enqueue(payload)

    processed = await process_next(store, build_demo_registry(), timeout=1)

    assert processed is True
    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "succeeded"
    assert run["output"] == "mock response"
    assert await redis_client.llen(PROCESSING_KEY) == 0

    events = await store.read_events(payload.run_id, block_ms=10)
    assert events[-1][1]["type"] == "done"
    await redis_client.delete(
        run_key(payload.run_id), events_key(payload.run_id), cancel_key(payload.run_id)
    )


async def test_process_next_discards_malformed_jobs(redis_client: Any) -> None:
    store = RunStore(redis_client)
    await redis_client.lpush(QUEUE_KEY, "not json")

    processed = await process_next(store, build_demo_registry(), timeout=1)

    assert processed is True
    assert await redis_client.llen(PROCESSING_KEY) == 0
    assert await redis_client.llen(QUEUE_KEY) == 0


async def test_worker_recovers_jobs_left_in_processing(redis_client: Any) -> None:
    store = RunStore(redis_client)
    payload = RunPayload(run_id=f"test-{uuid.uuid4().hex}", graph=LINEAR, input={})
    await store.create_run(payload)
    await store.enqueue(payload)
    assert await store.dequeue(timeout=1) is not None

    recovered = await store.requeue_processing()

    assert recovered == 1
    assert await process_next(store, build_demo_registry(), timeout=1) is True
    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "succeeded"
    await redis_client.delete(
        run_key(payload.run_id), events_key(payload.run_id), cancel_key(payload.run_id)
    )
