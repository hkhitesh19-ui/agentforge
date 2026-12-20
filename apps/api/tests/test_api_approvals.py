import json
import uuid
from collections.abc import Awaitable
from typing import cast

from agentforge_engine.queue import QUEUE_KEY
from httpx import AsyncClient
from redis.asyncio import Redis

GRAPH = {
    "schemaVersion": "1",
    "name": "Approval gate",
    "nodes": [
        {"id": "start", "type": "start"},
        {
            "id": "run-code",
            "type": "tool",
            "config": {"toolName": "code.execute", "arguments": {"code": "print(1)"}},
        },
        {"id": "end", "type": "end"},
    ],
    "edges": [
        {"id": "e1", "source": "start", "target": "run-code"},
        {"id": "e2", "source": "run-code", "target": "end"},
    ],
}


async def test_tools_catalogue_marks_consequential_tools(client: AsyncClient) -> None:
    response = await client.get("/api/v1/tools")

    assert response.status_code == 200
    by_name = {tool["name"]: tool for tool in response.json()}
    assert by_name["code.execute"]["consequential"] is True
    assert by_name["slack.post_message"]["consequential"] is True
    assert by_name["github.create_comment"]["consequential"] is True
    assert by_name["demo.order_status"]["consequential"] is False


async def test_testing_a_consequential_tool_requires_approval(client: AsyncClient) -> None:
    denied = await client.post(
        "/api/v1/tools/slack.post_message/test", json={"input": {"text": "hello"}}
    )
    approved = await client.post(
        "/api/v1/tools/slack.post_message/test",
        json={"input": {"text": "hello"}, "approved": True},
    )

    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "APPROVAL_REQUIRED"
    assert approved.status_code == 200
    assert approved.json()["ok"] is False
    assert approved.json()["error"]["code"] == "SLACK_NOT_CONFIGURED"


async def test_run_payload_carries_approvals(client: AsyncClient, redis_client: Redis) -> None:
    response = await client.post(
        "/api/v1/runs",
        json={
            "graph": GRAPH,
            "input": {},
            "approvals": ["code.execute"],
        },
    )

    assert response.status_code == 202
    run_id = response.json()["runId"]
    raw = await cast(Awaitable[list[str]], redis_client.lrange(QUEUE_KEY, 0, -1))
    queued = [json.loads(item) for item in raw]
    payload = next(item for item in queued if item["run_id"] == run_id)
    assert payload["approvals"] == ["code.execute"]


async def test_rejects_too_many_approvals(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/runs",
        json={
            "graph": GRAPH,
            "input": {},
            "approvals": [f"tool.{index}" for index in range(21)],
        },
    )

    assert response.status_code == 422


async def test_unknown_workflow_is_still_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/runs",
        json={"workflowId": str(uuid.uuid4()), "input": {}, "approvals": ["code.execute"]},
    )

    assert response.status_code == 404
