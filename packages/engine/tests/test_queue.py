import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from redis.asyncio import Redis

from agentforge_engine.events import redact_text
from agentforge_engine.jobs import execute_run_job
from agentforge_engine.queue import (
    PROCESSING_KEY,
    QUEUE_KEY,
    RunPayload,
    RunStore,
    cancel_key,
    events_key,
    run_key,
)
from agentforge_engine.tools.demo import build_demo_registry

LINEAR = {
    "schemaVersion": "1",
    "name": "Queue test workflow",
    "nodes": [
        {"id": "start", "type": "start"},
        {"id": "answer", "type": "llm", "config": {"systemPrompt": "SECRET_PROMPT"}},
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


@pytest.fixture
def store(redis_client: Any) -> RunStore:
    return RunStore(redis_client)


def new_payload(**overrides: object) -> RunPayload:
    data: dict[str, object] = {
        "run_id": f"test-{uuid.uuid4().hex}",
        "graph": LINEAR,
        "input": {"question": "where is 1001?"},
        "provider": "mock",
    }
    data.update(overrides)
    return RunPayload.model_validate(data)


async def cleanup(redis: Redis, run_id: str) -> None:
    await redis.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_queue_round_trip(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()
    await store.create_run(payload)
    await store.enqueue(payload)

    raw = await store.dequeue(timeout=1)

    assert raw is not None
    assert json.loads(raw)["run_id"] == payload.run_id
    assert await redis_client.llen(PROCESSING_KEY) == 1
    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "queued"

    await store.ack(raw)
    assert await redis_client.llen(PROCESSING_KEY) == 0
    await cleanup(redis_client, payload.run_id)


async def test_requeue_processing_recovers_unacked_jobs(redis_client: Any, store: RunStore) -> None:
    first = new_payload()
    second = new_payload()
    await store.enqueue(first)
    await store.enqueue(second)
    assert await store.dequeue(timeout=1) is not None
    assert await store.dequeue(timeout=1) is not None

    moved = await store.requeue_processing()

    assert moved == 2
    assert await redis_client.llen(QUEUE_KEY) == 2
    assert await redis_client.llen(PROCESSING_KEY) == 0


async def test_cancel_flag(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()

    assert await store.is_cancelled(payload.run_id) is False
    await store.request_cancel(payload.run_id)
    assert await store.is_cancelled(payload.run_id) is True
    await cleanup(redis_client, payload.run_id)


async def test_events_keep_their_order(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()
    for index in range(3):
        await store.append_event(
            payload.run_id, {"type": "token", "seq": index, "delta": str(index)}
        )

    entries = await store.read_events(payload.run_id, block_ms=10)

    assert [event["seq"] for _, event in entries] == [0, 1, 2]
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_streams_ordered_events(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()
    await store.create_run(payload)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    types = [event["type"] for _, event in entries]
    assert types == [
        "node_start",
        "node_end",
        "node_start",
        "token",
        "token",
        "node_end",
        "node_start",
        "node_end",
        "done",
    ]
    assert [event["seq"] for _, event in entries] == list(range(1, 10))
    assert (
        "".join(event["delta"] for _, event in entries if event["type"] == "token")
        == "mock response"
    )

    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "succeeded"
    assert run["output"] == "mock response"
    assert run["usage"] is None
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_does_not_leak_prompts(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()
    await store.create_run(payload)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    rendered = json.dumps([event for _, event in entries if event["type"] != "done"], default=str)
    assert "SECRET_PROMPT" not in rendered
    assert "where is 1001" not in rendered
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_reports_compile_errors(redis_client: Any, store: RunStore) -> None:
    graph = {
        "schemaVersion": "1",
        "name": "Unknown tool",
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "lookup", "type": "tool", "config": {"toolName": "not.registered"}},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "lookup"},
            {"id": "e2", "source": "lookup", "target": "end"},
        ],
    }
    payload = new_payload(graph=graph)
    await store.create_run(payload)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    events = [event for _, event in entries]
    assert events[0]["type"] == "error"
    assert events[0]["code"] == "UNKNOWN_TOOL"
    assert events[-1]["type"] == "done"
    assert events[-1]["status"] == "failed"
    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "failed"
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_reports_step_limit(redis_client: Any, store: RunStore) -> None:
    payload = new_payload(graph={**LINEAR, "settings": {"maxSteps": 2}})
    await store.create_run(payload)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    events = [event for _, event in entries]
    assert events[-2]["type"] == "error"
    assert events[-2]["code"] == "STEP_LIMIT_EXCEEDED"
    assert events[-1]["status"] == "failed"
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_honours_cancellation(redis_client: Any, store: RunStore) -> None:
    payload = new_payload()
    await store.create_run(payload)
    await store.request_cancel(payload.run_id)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    events = [event for _, event in entries]
    assert events[0]["code"] == "CANCELLED"
    assert events[-1]["status"] == "cancelled"
    run = await store.get_run(payload.run_id)
    assert run is not None
    assert run["status"] == "cancelled"
    await cleanup(redis_client, payload.run_id)


async def test_execute_run_job_requires_a_configured_provider(
    redis_client: Any, store: RunStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    payload = new_payload(provider="openai", model="gpt-test")
    await store.create_run(payload)

    await execute_run_job(store, payload, registry=build_demo_registry())

    entries = await store.read_events(payload.run_id, block_ms=10)
    events = [event for _, event in entries]
    assert events[0]["code"] == "PROVIDER_NOT_CONFIGURED"
    assert events[-1]["status"] == "failed"
    await cleanup(redis_client, payload.run_id)


@pytest.mark.parametrize(
    "text",
    [
        "failed with key sk-abcdefgh12345",
        "Authorization: Bearer abc.def.ghi",
        "password=hunter2",
        "postgresql://agentforge:supersecret@postgres:5432/agentforge",
    ],
)
def test_redact_text_masks_credentials(text: str) -> None:
    redacted = redact_text(text)

    assert "[redacted]" in redacted
    for fragment in ("sk-abcdefgh12345", "abc.def.ghi", "hunter2", "supersecret"):
        assert fragment not in redacted


def test_redact_text_leaves_normal_messages_alone() -> None:
    assert redact_text("Order 1001 shipped") == "Order 1001 shipped"


def test_engine_events_serialise_to_camel_case() -> None:
    from agentforge_engine.events import EngineEvent

    payload = EngineEvent(
        type="node_end",
        node_id="answer",
        node_type="llm",
        status="ok",
        duration_ms=3,
        summary="answered",
    ).as_dict()

    assert payload == {
        "type": "node_end",
        "nodeId": "answer",
        "nodeType": "llm",
        "status": "ok",
        "durationMs": 3,
        "summary": "answered",
    }


async def test_execute_run_job_calls_the_success_hook(redis_client: Any, store: RunStore) -> None:
    payload = new_payload().model_copy(update={"session_id": "session-1"})
    await store.create_run(payload)
    seen: list[tuple[str, str | None]] = []

    async def on_success(result: Any, job: Any) -> None:
        seen.append((result.status, job.session_id))

    await execute_run_job(store, payload, registry=build_demo_registry(), on_success=on_success)

    assert seen == [("succeeded", "session-1")]
    await cleanup(redis_client, payload.run_id)
