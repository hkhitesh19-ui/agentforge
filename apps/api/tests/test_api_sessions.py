import json
import uuid
from collections.abc import AsyncIterator, Awaitable
from typing import Any, cast

import pytest
from agentforge_engine.queue import QUEUE_KEY
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text

from app.db.session import SessionFactory
from tests.cleanup import delete_new_rows, snapshot_ids

GRAPH = {
    "schemaVersion": "1",
    "name": "Session run",
    "nodes": [
        {"id": "start", "type": "start"},
        {"id": "answer", "type": "llm", "config": {"model": "mock-llm"}},
        {"id": "end", "type": "end"},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "answer"},
        {"id": "e2", "source": "answer", "target": "end"},
    ],
}


@pytest.fixture(autouse=True)
async def clean_sessions(services_ready: None) -> AsyncIterator[None]:
    sessions = await snapshot_ids("sessions")
    yield
    await delete_new_rows("sessions", sessions)


async def create_session(client: AsyncClient, title: str = "Support chat") -> dict[str, Any]:
    response = await client.post("/api/v1/sessions", json={"title": title})
    assert response.status_code == 201
    return dict(response.json())


async def test_creates_lists_and_resumes_a_session(client: AsyncClient) -> None:
    created = await create_session(client)

    assert created["title"] == "Support chat"
    assert created["messages"] == []

    detail = await client.get(f"/api/v1/sessions/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == created["id"]

    listing = await client.get("/api/v1/sessions")
    assert any(item["id"] == created["id"] for item in listing.json())


async def test_unknown_or_malformed_session_ids_return_404(client: AsyncClient) -> None:
    missing = await client.get(f"/api/v1/sessions/{uuid.uuid4()}")
    malformed = await client.get("/api/v1/sessions/not-a-uuid")

    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "SESSION_NOT_FOUND"
    assert malformed.status_code == 404


async def test_run_with_unknown_session_is_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/runs",
        json={"graph": GRAPH, "input": {}, "sessionId": str(uuid.uuid4())},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "SESSION_NOT_FOUND"


async def test_run_includes_session_history_in_the_queued_payload(
    client: AsyncClient, redis_client: Redis
) -> None:
    created = await create_session(client)
    state = {
        "messages": [
            {"role": "user", "content": "Where is order 1001?", "at": "2026-12-18T00:00:00Z"},
            {"role": "assistant", "content": "It shipped.", "at": "2026-12-18T00:00:01Z"},
        ]
    }
    async with SessionFactory() as session:
        await session.execute(
            text("UPDATE sessions SET state = CAST(:state AS jsonb) WHERE id = CAST(:id AS uuid)"),
            {"state": json.dumps(state), "id": created["id"]},
        )
        await session.commit()

    response = await client.post(
        "/api/v1/runs",
        json={"graph": GRAPH, "input": {"question": "And 1002?"}, "sessionId": created["id"]},
    )
    assert response.status_code == 202

    raw = await cast(Awaitable[str | None], redis_client.lindex(QUEUE_KEY, 0))
    assert raw is not None
    payload = json.loads(raw)
    assert payload["session_id"] == created["id"]
    assert [item["content"] for item in payload["history"]] == [
        "Where is order 1001?",
        "It shipped.",
    ]


async def test_delete_removes_a_session(client: AsyncClient) -> None:
    created = await create_session(client)

    assert (await client.delete(f"/api/v1/sessions/{created['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/sessions/{created['id']}")).status_code == 404
