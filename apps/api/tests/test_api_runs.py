import json
import uuid
from typing import Any, cast

from agentforge_engine import RunPayload, RunStore, build_demo_registry, execute_run_job
from agentforge_engine.queue import cancel_key, events_key, run_key
from httpx import AsyncClient
from redis.asyncio import Redis

LINEAR = {
    "schemaVersion": "1",
    "name": "Queued linear workflow",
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


async def start_run(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    response = await client.post("/api/v1/runs", json={"graph": LINEAR, "input": {}, **overrides})
    assert response.status_code == 202, response.text
    return cast(dict[str, Any], response.json())


async def drain_one(redis_client: Redis) -> None:
    """Act as the worker for a single queued job."""
    store = RunStore(redis_client)
    raw = await store.dequeue(timeout=1)
    assert raw is not None
    await execute_run_job(
        store, RunPayload.model_validate_json(raw), registry=build_demo_registry()
    )
    await store.ack(raw)


async def read_sse(
    client: AsyncClient, url: str, headers: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    async with client.stream("GET", url, headers=headers) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        async for line in response.aiter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: ") :]))
    return events


async def test_start_run_queues_a_job(client: AsyncClient, redis_client: Redis) -> None:
    body = await start_run(client)
    run_id = body["runId"]

    assert body["status"] == "queued"
    assert body["eventsUrl"] == f"/api/v1/runs/{run_id}/events"

    status = await client.get(f"/api/v1/runs/{run_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "queued"

    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_stream_replays_the_whole_run(client: AsyncClient, redis_client: Redis) -> None:
    body = await start_run(client)
    run_id = body["runId"]
    await drain_one(redis_client)

    events = await read_sse(client, f"/api/v1/runs/{run_id}/events")

    types = [event["type"] for event in events]
    assert types[0] == "node_start"
    assert "token" in types
    assert types[-1] == "done"
    assert events[-1]["status"] == "succeeded"
    assert events[-1]["output"] == "mock response"
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))

    status = await client.get(f"/api/v1/runs/{run_id}")
    assert status.json()["status"] == "succeeded"

    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_stream_resumes_after_last_event_id(client: AsyncClient, redis_client: Redis) -> None:
    body = await start_run(client)
    run_id = body["runId"]
    await drain_one(redis_client)

    url = f"/api/v1/runs/{run_id}/events"
    all_events: list[str] = []
    last_id = None
    async with client.stream("GET", url) as response:
        async for line in response.aiter_lines():
            if line.startswith("id: "):
                last_id = line[len("id: ") :]
            if line.startswith("data: "):
                all_events.append(line)
            if len(all_events) == 2:
                break
    assert last_id is not None

    remaining = await read_sse(client, url, headers={"Last-Event-ID": last_id})
    assert remaining[0]["seq"] == 3
    assert remaining[-1]["type"] == "done"
    assert len(remaining) == 7

    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_cancel_marks_a_queued_run(client: AsyncClient, redis_client: Redis) -> None:
    body = await start_run(client)
    run_id = body["runId"]

    response = await client.post(f"/api/v1/runs/{run_id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelling"

    await drain_one(redis_client)
    status = await client.get(f"/api/v1/runs/{run_id}")
    assert status.json()["status"] == "cancelled"

    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_cancel_is_rejected_once_a_run_finished(
    client: AsyncClient, redis_client: Redis
) -> None:
    body = await start_run(client)
    run_id = body["runId"]
    await drain_one(redis_client)

    response = await client.post(f"/api/v1/runs/{run_id}/cancel")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "RUN_NOT_CANCELLABLE"
    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))


async def test_start_run_rejects_invalid_graphs(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/runs", json={"graph": {**LINEAR, "edges": []}, "input": {}}
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "WORKFLOW_INVALID"


async def test_start_run_rejects_compile_errors(client: AsyncClient) -> None:
    graph = {
        "schemaVersion": "1",
        "name": "Memory workflow",
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "memory", "type": "memory"},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "memory"},
            {"id": "e2", "source": "memory", "target": "end"},
        ],
    }

    response = await client.post("/api/v1/runs", json={"graph": graph, "input": {}})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "NODE_TYPE_NOT_SUPPORTED"


async def test_start_run_requires_a_configured_provider(
    client: AsyncClient, monkeypatch: Any
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = await client.post(
        "/api/v1/runs",
        json={"graph": LINEAR, "provider": "openai", "model": "gpt-test"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "PROVIDER_NOT_CONFIGURED"


async def test_unknown_run_returns_404(client: AsyncClient) -> None:
    missing = uuid.uuid4().hex

    assert (await client.get(f"/api/v1/runs/{missing}")).status_code == 404
    assert (await client.get(f"/api/v1/runs/{missing}/events")).status_code == 404
    assert (await client.post(f"/api/v1/runs/{missing}/cancel")).status_code == 404


async def test_stream_does_not_contain_prompts(client: AsyncClient, redis_client: Redis) -> None:
    body = await start_run(client)
    run_id = body["runId"]
    await drain_one(redis_client)

    events = await read_sse(client, f"/api/v1/runs/{run_id}/events")

    rendered = json.dumps([event for event in events if event["type"] != "done"])
    assert "SECRET_PROMPT" not in rendered
    await redis_client.delete(run_key(run_id), events_key(run_id), cancel_key(run_id))
