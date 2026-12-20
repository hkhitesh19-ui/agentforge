import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from agentforge_engine import (
    RunPayload,
    RunStore,
    build_default_registry,
    execute_run_job,
    persist_run_history,
)
from agentforge_engine.queue import events_key, run_key
from httpx import AsyncClient
from redis.asyncio import Redis

from app.db.session import SessionFactory
from tests.cleanup import delete_new_rows, snapshot_ids

BRANCHING: dict[str, Any] = {
    "schemaVersion": "1",
    "name": "Order lookup",
    "nodes": [
        {"id": "start", "type": "start"},
        {
            "id": "classify",
            "type": "condition",
            "config": {"expression": "input.intent == 'order_status'"},
        },
        {
            "id": "lookup",
            "type": "tool",
            "config": {
                "toolName": "demo.order_status",
                "arguments": {"order_id": "input.orderId"},
            },
        },
        {"id": "answer", "type": "llm"},
        {"id": "end", "type": "end"},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "classify"},
        {"id": "e2", "source": "classify", "target": "lookup", "sourceHandle": "true"},
        {"id": "e3", "source": "classify", "target": "answer", "sourceHandle": "false"},
        {"id": "e4", "source": "lookup", "target": "end"},
        {"id": "e5", "source": "answer", "target": "end"},
    ],
}


@pytest.fixture(autouse=True)
async def clean_runs(services_ready: None) -> AsyncIterator[None]:
    runs = await snapshot_ids("runs")
    yield
    await delete_new_rows("runs", runs)


async def run_and_persist(
    redis: Redis,
    *,
    graph: dict[str, Any] | None = None,
    run_input: dict[str, Any] | None = None,
    workflow_id: str | None = None,
) -> str:
    payload = RunPayload(
        run_id=uuid.uuid4().hex,
        graph=graph or BRANCHING,
        input=run_input or {"intent": "order_status", "orderId": "1001"},
        provider="mock",
        workflow_id=workflow_id,
    )
    store = RunStore(redis)
    await store.create_run(payload)
    await execute_run_job(store, payload, registry=build_default_registry())
    run = await store.get_run(payload.run_id)
    assert run is not None
    entries = await store.read_events(payload.run_id, block_ms=10)
    await persist_run_history(
        SessionFactory, run=run, events=[data for _, data in entries], payload=payload
    )
    return payload.run_id


async def test_lists_and_traces_a_persisted_run(client: AsyncClient, redis_client: Redis) -> None:
    run_id = await run_and_persist(redis_client)

    listing = await client.get("/api/v1/runs")
    assert listing.status_code == 200
    summary = listing.json()[0]
    assert summary["runId"] == run_id
    assert summary["status"] == "succeeded"
    assert summary["durationMs"] is not None
    assert summary["usageAvailable"] is False
    assert summary["totalTokens"] is None
    assert summary["costUsd"] is None
    assert summary["costStatus"] == "unavailable"

    trace = await client.get(f"/api/v1/runs/{run_id}/trace")
    assert trace.status_code == 200
    body = trace.json()
    assert [step["nodeId"] for step in body["steps"]] == [
        "start",
        "classify",
        "lookup",
        "end",
    ]
    assert body["toolCalls"] == [
        {"seq": 0, "toolName": "demo.order_status", "status": "ok", "durationMs": 0}
    ]
    assert {event["type"] for event in body["events"]} >= {
        "node_start",
        "node_end",
        "tool_call",
        "tool_result",
        "done",
    }
    assert body["input"] == {"intent": "order_status", "orderId": "1001"}
    assert body["output"] is not None


async def test_filters_history_by_workflow(client: AsyncClient, redis_client: Redis) -> None:
    workflow_id = str(uuid.uuid4())
    matched = await run_and_persist(redis_client, workflow_id=workflow_id)
    other = await run_and_persist(redis_client)

    filtered = await client.get(f"/api/v1/runs?workflowId={workflow_id}")
    ids = [item["runId"] for item in filtered.json()]
    invalid = await client.get("/api/v1/runs?workflowId=not-a-uuid")

    assert ids == [matched]
    assert other not in ids
    assert invalid.status_code == 422


async def test_history_survives_redis_expiry_and_events_replay(
    client: AsyncClient, redis_client: Redis
) -> None:
    run_id = await run_and_persist(redis_client)

    await redis_client.delete(run_key(run_id))
    status = await client.get(f"/api/v1/runs/{run_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "succeeded"

    await redis_client.delete(events_key(run_id))
    replay = await client.get(f"/api/v1/runs/{run_id}/events")
    assert replay.status_code == 200
    assert replay.headers["content-type"].startswith("text/event-stream")
    assert '"type": "node_start"' in replay.text
    assert '"type": "done"' in replay.text

    missing = await client.get(f"/api/v1/runs/{uuid.uuid4().hex}/trace")
    assert missing.status_code == 404


async def test_failed_run_keeps_error_and_marks_usage_unavailable(
    client: AsyncClient, redis_client: Redis
) -> None:
    broken = {
        "schemaVersion": "1",
        "name": "Broken tool",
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
    run_id = await run_and_persist(redis_client, graph=broken)

    trace = await client.get(f"/api/v1/runs/{run_id}/trace")
    body = trace.json()
    assert body["run"]["status"] == "failed"
    assert body["error"]["code"]
    assert body["run"]["usageAvailable"] is False
    assert body["run"]["totalTokens"] is None
