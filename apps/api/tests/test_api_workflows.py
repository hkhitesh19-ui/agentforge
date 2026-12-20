from collections.abc import Callable
from typing import Any

from httpx import AsyncClient

LINEAR = {
    "schemaVersion": "1",
    "name": "Linear test workflow",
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

BRANCHING = {
    "schemaVersion": "1",
    "name": "Order status workflow",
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


async def test_validate_accepts_a_valid_fixture(
    client: AsyncClient, load_fixture: Callable[[str], Any]
) -> None:
    response = await client.post(
        "/api/v1/workflows/validate", json=load_fixture("valid/branching.json")
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True


async def test_validate_reports_typed_issues(
    client: AsyncClient, load_fixture: Callable[[str], Any]
) -> None:
    response = await client.post(
        "/api/v1/workflows/validate", json=load_fixture("invalid/cycle-without-loop-flag.json")
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    codes = {issue["code"] for issue in body["issues"]}
    assert "UNEXPECTED_CYCLE" in codes
    assert "edgeId" in body["issues"][0]


async def test_validate_rejects_a_non_object_body(client: AsyncClient) -> None:
    response = await client.post("/api/v1/workflows/validate", json=["not", "a", "workflow"])

    assert response.status_code == 422


async def test_execute_runs_a_linear_workflow_with_the_mock_provider(
    client: AsyncClient,
) -> None:
    response = await client.post("/api/v1/workflows/execute", json={"graph": LINEAR, "input": {}})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["provider"] == "mock"
    assert body["output"] == "mock response"
    assert [step["nodeId"] for step in body["steps"]] == ["start", "answer", "end"]
    assert body["steps"][0]["durationMs"] >= 0
    assert body["toolCalls"] == []
    assert body["usage"] is None
    assert body["error"] is None


async def test_execute_records_tool_activity(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/workflows/execute",
        json={"graph": BRANCHING, "input": {"intent": "order_status", "orderId": "1001"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["output"] == {"result": {"found": True, "orderId": "1001", "status": "shipped"}}
    assert body["toolCalls"] == [
        {
            "toolName": "demo.order_status",
            "status": "ok",
            "durationMs": body["toolCalls"][0]["durationMs"],
        }
    ]


async def test_execute_rejects_an_invalid_graph(client: AsyncClient) -> None:
    invalid = {
        **LINEAR,
        "edges": [{"id": "e1", "source": "start", "target": "ghost"}],
    }

    response = await client.post("/api/v1/workflows/execute", json={"graph": invalid})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "WORKFLOW_INVALID"
    assert any(issue["code"] == "EDGE_UNKNOWN_NODE" for issue in detail["issues"])


async def test_execute_rejects_unsupported_node_types(client: AsyncClient) -> None:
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

    response = await client.post("/api/v1/workflows/execute", json={"graph": graph})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "NODE_TYPE_NOT_SUPPORTED"


async def test_execute_rejects_unknown_tools(client: AsyncClient) -> None:
    graph = {
        "schemaVersion": "1",
        "name": "Unknown tool workflow",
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

    response = await client.post("/api/v1/workflows/execute", json={"graph": graph})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "UNKNOWN_TOOL"


async def test_execute_requires_a_configured_provider(
    client: AsyncClient, monkeypatch: Any
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = await client.post(
        "/api/v1/workflows/execute",
        json={"graph": LINEAR, "provider": "openai", "model": "gpt-test"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "PROVIDER_NOT_CONFIGURED"
    assert "OPENAI_API_KEY" in detail["message"]


async def test_execute_reports_runtime_failures_as_run_results(client: AsyncClient) -> None:
    graph = {**LINEAR, "settings": {"maxSteps": 2}}

    response = await client.post("/api/v1/workflows/execute", json={"graph": graph})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["output"] is None
    assert body["usage"] is None
    assert body["error"]["code"] == "STEP_LIMIT_EXCEEDED"


async def test_execute_does_not_return_prompts(client: AsyncClient) -> None:
    response = await client.post("/api/v1/workflows/execute", json={"graph": LINEAR})

    assert response.status_code == 200
    assert "SECRET_PROMPT" not in response.text
