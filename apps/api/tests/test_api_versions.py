import json
import uuid
from collections.abc import AsyncIterator, Awaitable
from typing import Any, cast

import pytest
from agentforge_engine.queue import QUEUE_KEY
from httpx import AsyncClient
from redis.asyncio import Redis

from tests.cleanup import delete_new_rows, snapshot_ids


def graph(*, name: str = "Versioned workflow", extra: bool = False) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = [
        {"id": "start", "type": "start"},
        {"id": "answer", "type": "llm", "config": {"model": "mock-llm"}},
        {"id": "end", "type": "end"},
    ]
    edges: list[dict[str, Any]] = [
        {"id": "e1", "source": "start", "target": "answer"},
        {"id": "e2", "source": "answer", "target": "end"},
    ]
    if extra:
        nodes.insert(2, {"id": "note", "type": "memory", "config": {}})
        edges = [
            {"id": "e1", "source": "start", "target": "note"},
            {"id": "e3", "source": "note", "target": "answer"},
            {"id": "e2", "source": "answer", "target": "end"},
        ]
    return {"schemaVersion": "1", "name": name, "nodes": nodes, "edges": edges}


@pytest.fixture(autouse=True)
async def clean_workflows(services_ready: None) -> AsyncIterator[None]:
    workflows = await snapshot_ids("workflows")
    keys = await snapshot_ids("api_keys")
    yield
    await delete_new_rows("workflows", workflows)
    await delete_new_rows("api_keys", keys)


async def create(client: AsyncClient, document: dict[str, Any] | None = None) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/workflows",
        json={"name": "Versioned workflow", "graph": document or graph()},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def queue_payload(redis: Redis) -> dict[str, Any]:
    raw = await cast(Awaitable[str | None], redis.lindex(QUEUE_KEY, 0))
    assert raw is not None
    return cast(dict[str, Any], json.loads(raw))


async def test_create_and_update_a_workflow(client: AsyncClient) -> None:
    created = await create(client)

    assert created["versions"] == []
    assert created["publishedVersion"] is None
    assert [node["id"] for node in created["graph"]["nodes"]] == ["start", "answer", "end"]

    updated = await client.put(
        f"/api/v1/workflows/{created['id']}", json={"graph": graph(name="Renamed")}
    )
    assert updated.status_code == 200
    assert updated.json()["graph"]["name"] == "Renamed"

    listing = await client.get("/api/v1/workflows")
    assert any(item["id"] == created["id"] for item in listing.json())


async def test_invalid_graph_is_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/workflows",
        json={"name": "Broken", "graph": {"schemaVersion": "1", "nodes": [], "edges": []}},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "WORKFLOW_INVALID"


async def test_publish_creates_one_version_and_reuses_it(client: AsyncClient) -> None:
    created = await create(client)

    first = await client.post(f"/api/v1/workflows/{created['id']}/publish")
    second = await client.post(f"/api/v1/workflows/{created['id']}/publish")

    assert first.status_code == 200
    assert first.json() == {"version": 1, "created": True, "publishedVersion": 1}
    assert second.json() == {"version": 1, "created": False, "publishedVersion": 1}

    versions = await client.get(f"/api/v1/workflows/{created['id']}/versions")
    assert [item["version"] for item in versions.json()] == [1]


async def test_compare_and_rollback_between_versions(client: AsyncClient) -> None:
    created = await create(client)
    await client.post(f"/api/v1/workflows/{created['id']}/publish")

    await client.put(
        f"/api/v1/workflows/{created['id']}",
        json={"graph": graph(name="Second draft", extra=True)},
    )
    published = await client.post(f"/api/v1/workflows/{created['id']}/publish")
    assert published.json()["version"] == 2

    diff = await client.get(f"/api/v1/workflows/{created['id']}/versions/1/compare/2")
    assert diff.status_code == 200
    body = diff.json()
    assert body["nodesAdded"] == ["note"]
    assert body["nodesRemoved"] == []
    assert body["edgesAdded"] == ["e3"]
    assert body["edgesRemoved"] == []
    assert {"key": "name", "before": "Versioned workflow", "after": "Second draft"} in body[
        "settingsChanged"
    ]

    rolled_back = await client.post(
        f"/api/v1/workflows/{created['id']}/rollback", json={"version": 1}
    )
    assert rolled_back.status_code == 200
    assert rolled_back.json()["publishedVersion"] == 1

    missing = await client.post(f"/api/v1/workflows/{created['id']}/rollback", json={"version": 9})
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "VERSION_NOT_FOUND"


async def test_run_uses_the_published_version(client: AsyncClient, redis_client: Redis) -> None:
    created = await create(client)
    await client.post(f"/api/v1/workflows/{created['id']}/publish")

    response = await client.post(
        "/api/v1/runs", json={"workflowId": created["id"], "input": {"question": "hi"}}
    )

    assert response.status_code == 202
    payload = await queue_payload(redis_client)
    assert payload["workflow_id"] == created["id"]
    assert payload["version_id"]
    assert payload["graph"]["name"] == "Versioned workflow"

    status = await client.get(f"/api/v1/runs/{response.json()['runId']}")
    assert status.json()["versionId"] == payload["version_id"]


async def test_version_pinned_run_ignores_a_newer_publish(
    client: AsyncClient, redis_client: Redis
) -> None:
    created = await create(client)
    await client.post(f"/api/v1/workflows/{created['id']}/publish")
    await client.post("/api/v1/runs", json={"workflowId": created["id"], "input": {}})
    pinned = await queue_payload(redis_client)
    version_id = pinned["version_id"]

    await client.put(
        f"/api/v1/workflows/{created['id']}",
        json={"graph": graph(name="Newer draft", extra=True)},
    )
    await client.post(f"/api/v1/workflows/{created['id']}/publish")
    await redis_client.delete(QUEUE_KEY)

    response = await client.post("/api/v1/runs", json={"versionId": version_id, "input": {}})
    assert response.status_code == 202
    payload = await queue_payload(redis_client)
    assert payload["version_id"] == version_id
    assert payload["graph"]["name"] == "Versioned workflow"


async def test_run_source_errors(client: AsyncClient, redis_client: Redis) -> None:
    created = await create(client)
    other = await create(client)

    no_source = await client.post("/api/v1/runs", json={"input": {}})
    conflict = await client.post(
        "/api/v1/runs", json={"graph": graph(), "workflowId": created["id"]}
    )
    unpublished = await client.post("/api/v1/runs", json={"workflowId": created["id"], "input": {}})
    unknown_version = await client.post(
        "/api/v1/runs", json={"versionId": str(uuid.uuid4()), "input": {}}
    )

    await client.post(f"/api/v1/workflows/{created['id']}/publish")
    await client.post("/api/v1/runs", json={"workflowId": created["id"], "input": {}})
    version_id = (await queue_payload(redis_client))["version_id"]

    mismatch = await client.post(
        "/api/v1/runs", json={"workflowId": other["id"], "versionId": version_id}
    )

    assert no_source.json()["detail"]["code"] == "RUN_SOURCE_REQUIRED"
    assert conflict.json()["detail"]["code"] == "RUN_SOURCE_CONFLICT"
    assert unpublished.json()["detail"]["code"] == "NO_PUBLISHED_VERSION"
    assert unknown_version.status_code == 404
    assert mismatch.json()["detail"]["code"] == "VERSION_WORKFLOW_MISMATCH"
