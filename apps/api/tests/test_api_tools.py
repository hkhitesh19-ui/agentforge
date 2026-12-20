from httpx import AsyncClient

TOOLS = [
    "browser.inspect",
    "code.execute",
    "demo.appointment_slots",
    "demo.order_status",
    "docs.search",
    "github.create_comment",
    "http.request",
    "orders.lookup",
    "slack.post_message",
    "sql.query_readonly",
    "support.create_handoff",
    "web.search",
]


async def test_lists_the_tool_catalogue(client: AsyncClient) -> None:
    response = await client.get("/api/v1/tools")

    assert response.status_code == 200
    body = response.json()
    assert [tool["name"] for tool in body] == TOOLS
    for tool in body:
        assert tool["safety"]
        assert tool["inputSchema"]["type"] == "object"


async def test_runs_the_demo_tool(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/demo.order_status/test", json={"input": {"order_id": "1001"}}
    )

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "result": {"found": True, "orderId": "1001", "status": "shipped"},
        "error": None,
    }


async def test_unknown_tool_returns_404(client: AsyncClient) -> None:
    response = await client.post("/api/v1/tools/not.a.tool/test", json={"input": {}})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "UNKNOWN_TOOL"


async def test_invalid_input_is_reported_without_echoing_values(client: AsyncClient) -> None:
    response = await client.post("/api/v1/tools/demo.order_status/test", json={"input": {}})

    body = response.json()
    assert response.status_code == 200
    assert body["ok"] is False
    assert body["error"]["code"] == "TOOL_INPUT_INVALID"
    assert body["result"] is None


async def test_http_tool_rejects_private_addresses(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/http.request/test", json={"input": {"url": "http://127.0.0.1/admin"}}
    )

    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "SSRF_BLOCKED"


async def test_http_tool_rejects_auth_headers_without_leaking_them(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/http.request/test",
        json={
            "input": {
                "url": "https://example.com/",
                "headers": {"Authorization": "Bearer sk-secret12345678"},
            }
        },
    )

    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "TOOL_INPUT_INVALID"
    assert "sk-secret12345678" not in response.text


async def test_sql_tool_runs_a_select(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/sql.query_readonly/test",
        json={"input": {"query": "SELECT product, units FROM sales ORDER BY units DESC"}},
    )

    body = response.json()
    assert body["ok"] is True
    assert body["result"]["columns"] == ["product", "units"]
    assert body["result"]["rowCount"] > 0


async def test_sql_tool_rejects_writes(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/sql.query_readonly/test",
        json={"input": {"query": "DELETE FROM sales"}},
    )

    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "SQL_NOT_READONLY"


async def test_web_search_says_it_is_mock(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/tools/web.search/test", json={"input": {"query": "agent workflows"}}
    )

    body = response.json()
    assert body["ok"] is True
    assert body["result"]["live"] is False
    assert body["result"]["provider"] == "mock"
