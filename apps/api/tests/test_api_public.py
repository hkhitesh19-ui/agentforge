import hashlib
import uuid
from collections.abc import AsyncIterator, Awaitable
from typing import Any, cast

import pytest
from agentforge_engine.queue import QUEUE_KEY
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionFactory
from tests.cleanup import delete_new_rows, snapshot_ids

ADMIN = "test-admin-token"


def graph(*, name: str = "Public workflow", extra: bool = False) -> dict[str, Any]:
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


@pytest.fixture
def admin(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(get_settings(), "admin_token", ADMIN)
    return ADMIN


@pytest.fixture(autouse=True)
async def clean(services_ready: None) -> AsyncIterator[None]:
    workflows = await snapshot_ids("workflows")
    keys = await snapshot_ids("api_keys")
    yield
    await delete_new_rows("workflows", workflows)
    await delete_new_rows("api_keys", keys)


async def create_workflow(
    client: AsyncClient, document: dict[str, Any] | None = None, *, publish: bool = True
) -> str:
    response = await client.post(
        "/api/v1/workflows",
        json={"name": "Public workflow", "graph": document or graph()},
    )
    assert response.status_code == 201
    workflow_id = str(response.json()["id"])
    if publish:
        assert (await client.post(f"/api/v1/workflows/{workflow_id}/publish")).status_code == 200
    return workflow_id


async def create_key(client: AsyncClient, admin: str) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/api-keys", json={"name": "Demo key"}, headers={"X-Admin-Token": admin}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def queue_payload(redis: Redis) -> dict[str, Any]:
    raw = await cast(Awaitable[str | None], redis.lindex(QUEUE_KEY, 0))
    assert raw is not None
    return cast(dict[str, Any], __import__("json").loads(raw))


async def test_key_management_is_disabled_without_admin_token(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "admin_token", None)

    listing = await client.get("/api/v1/api-keys")
    creation = await client.post("/api/v1/api-keys", json={"name": "Demo"})

    assert listing.status_code == 503
    assert listing.json()["detail"]["code"] == "ADMIN_TOKEN_NOT_CONFIGURED"
    assert creation.status_code == 503


async def test_key_management_rejects_a_wrong_admin_token(client: AsyncClient, admin: str) -> None:
    missing = await client.get("/api/v1/api-keys")
    wrong = await client.get("/api/v1/api-keys", headers={"X-Admin-Token": "nope"})

    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert wrong.json()["detail"]["code"] == "ADMIN_UNAUTHORIZED"


async def test_creates_a_key_once_and_stores_only_a_hash(client: AsyncClient, admin: str) -> None:
    created = await create_key(client, admin)

    assert created["key"].startswith("af_")
    assert created["prefix"] == created["key"][:10]

    listing = await client.get("/api/v1/api-keys", headers={"X-Admin-Token": admin})
    items = listing.json()
    assert len(items) == 1
    assert "key" not in items[0]
    assert items[0]["prefix"] == created["prefix"]

    async with SessionFactory() as session:
        stored = await session.scalar(text("SELECT key_hash FROM api_keys"))
    assert stored == hashlib.sha256(created["key"].encode()).hexdigest()
    assert created["key"] not in stored


async def test_revoked_key_cannot_invoke(
    client: AsyncClient, admin: str, redis_client: Redis
) -> None:
    workflow_id = await create_workflow(client)
    created = await create_key(client, admin)

    revoked = await client.delete(
        f"/api/v1/api-keys/{created['id']}", headers={"X-Admin-Token": admin}
    )
    response = await client.post(
        "/api/v1/public/runs",
        json={"workflowId": workflow_id, "input": {}},
        headers={"X-API-Key": created["key"]},
    )

    assert revoked.status_code == 204
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "API_KEY_INVALID"


async def test_public_run_uses_the_published_version(
    client: AsyncClient, admin: str, redis_client: Redis
) -> None:
    workflow_id = await create_workflow(client)
    created = await create_key(client, admin)
    await client.put(
        f"/api/v1/workflows/{workflow_id}",
        json={"graph": graph(name="Unpublished draft", extra=True)},
    )

    response = await client.post(
        "/api/v1/public/runs",
        json={"workflowId": workflow_id, "input": {"question": "hello"}},
        headers={"X-API-Key": created["key"]},
    )

    assert response.status_code == 202
    payload = await queue_payload(redis_client)
    assert payload["graph"]["name"] == "Public workflow"
    assert payload["version_id"]
    assert payload["provider"] == "mock"

    status = await client.get(f"/api/v1/runs/{response.json()['runId']}")
    assert status.json()["workflowId"] == workflow_id
    assert status.json()["versionId"] == payload["version_id"]

    listing = await client.get("/api/v1/api-keys", headers={"X-Admin-Token": admin})
    assert listing.json()[0]["lastUsedAt"] is not None


async def test_public_run_requires_a_valid_key(client: AsyncClient, admin: str) -> None:
    workflow_id = await create_workflow(client)

    missing = await client.post(
        "/api/v1/public/runs", json={"workflowId": workflow_id, "input": {}}
    )
    invalid = await client.post(
        "/api/v1/public/runs",
        json={"workflowId": workflow_id, "input": {}},
        headers={"X-API-Key": "af_not-a-real-key"},
    )

    assert missing.status_code == 401
    assert missing.json()["detail"]["code"] == "API_KEY_REQUIRED"
    assert invalid.status_code == 401
    assert invalid.json()["detail"]["code"] == "API_KEY_INVALID"


async def test_public_run_requires_a_published_version(client: AsyncClient, admin: str) -> None:
    workflow_id = await create_workflow(client, publish=False)
    created = await create_key(client, admin)

    response = await client.post(
        "/api/v1/public/runs",
        json={"workflowId": workflow_id, "input": {}},
        headers={"X-API-Key": created["key"]},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "NO_PUBLISHED_VERSION"


async def test_public_run_rejects_an_unknown_workflow(client: AsyncClient, admin: str) -> None:
    created = await create_key(client, admin)

    response = await client.post(
        "/api/v1/public/runs",
        json={"workflowId": str(uuid.uuid4()), "input": {}},
        headers={"X-API-Key": created["key"]},
    )

    assert response.status_code == 404


async def test_public_run_is_rate_limited(
    client: AsyncClient,
    admin: str,
    redis_client: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workflow_id = await create_workflow(client)
    created = await create_key(client, admin)
    monkeypatch.setattr("app.api.routes.public.PUBLIC_RATE_LIMIT", 2)

    statuses = [
        (
            await client.post(
                "/api/v1/public/runs",
                json={"workflowId": workflow_id, "input": {}},
                headers={"X-API-Key": created["key"]},
            )
        )
        for _ in range(3)
    ]

    assert [response.status_code for response in statuses] == [202, 202, 429]
    assert statuses[2].json()["detail"]["code"] == "RATE_LIMITED"
    assert statuses[2].headers["Retry-After"] == "60"
