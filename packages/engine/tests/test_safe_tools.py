import ipaddress
from pathlib import Path

import httpx
import pytest

from agentforge_engine.compiler import compile_workflow
from agentforge_engine.tools.defaults import build_default_registry
from agentforge_engine.tools.http import HttpRequestTool, UnsafeUrl, ensure_public_url
from agentforge_engine.tools.registry import ToolError, ToolInputError, ToolRegistry
from agentforge_engine.tools.sql import ReadOnlySqlTool, ensure_demo_sales_db, validate_readonly_sql
from agentforge_engine.tools.web_search import WebSearchTool

PUBLIC_IP = "93.184.216.34"


async def public_resolver(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


async def private_resolver(host: str, port: int) -> list[str]:
    return ["10.1.2.3"]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/admin",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0/",
        "http://100.64.0.1/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://user:password@example.com/",
        "http://example.local/",
    ],
)
async def test_ssrf_blocks_non_public_targets(url: str) -> None:
    with pytest.raises(UnsafeUrl) as error:
        await ensure_public_url(url, resolver=public_resolver)

    assert error.value.code == "SSRF_BLOCKED"


async def test_ssrf_blocks_dns_answers_that_point_private() -> None:
    with pytest.raises(UnsafeUrl):
        await ensure_public_url("https://rebind.example.com/", resolver=private_resolver)


async def test_ssrf_allows_a_public_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HTTP_TOOL_ALLOWED_HOSTS", raising=False)

    url = await ensure_public_url("https://api.example.com/data", resolver=public_resolver)

    assert url == "https://api.example.com/data"
    assert ipaddress.ip_address(PUBLIC_IP).is_global


async def test_ssrf_allowlist_rejects_other_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_TOOL_ALLOWED_HOSTS", "api.example.com")

    with pytest.raises(UnsafeUrl):
        await ensure_public_url("https://other.example.com/", resolver=public_resolver)


async def test_http_tool_returns_a_capped_response() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=b'{"ok":true}',
        )

    registry = ToolRegistry()
    registry.register(
        HttpRequestTool(transport=httpx.MockTransport(handler), resolver=public_resolver)
    )

    result = await registry.execute("http.request", {"url": "https://api.example.com/data"})

    assert calls == ["https://api.example.com/data"]
    assert result["status"] == 200
    assert result["body"] == '{"ok":true}'
    assert result["truncated"] is False


async def test_http_tool_truncates_large_bodies() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100_000)

    registry = ToolRegistry()
    registry.register(
        HttpRequestTool(transport=httpx.MockTransport(handler), resolver=public_resolver)
    )

    result = await registry.execute("http.request", {"url": "https://api.example.com/big"})

    assert result["truncated"] is True
    assert len(result["body"]) <= 20_000


async def test_http_tool_does_not_follow_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})

    registry = ToolRegistry()
    registry.register(
        HttpRequestTool(transport=httpx.MockTransport(handler), resolver=public_resolver)
    )

    result = await registry.execute("http.request", {"url": "https://api.example.com/redirect"})

    assert result["status"] == 302


async def test_http_tool_maps_timeouts_to_a_typed_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    registry = ToolRegistry()
    registry.register(
        HttpRequestTool(transport=httpx.MockTransport(handler), resolver=public_resolver)
    )

    with pytest.raises(ToolError) as error:
        await registry.execute("http.request", {"url": "https://api.example.com/slow"})

    assert error.value.code == "HTTP_TIMEOUT"


async def test_http_tool_rejects_auth_headers() -> None:
    registry = ToolRegistry()
    registry.register(
        HttpRequestTool(
            transport=httpx.MockTransport(lambda request: httpx.Response(200)),
            resolver=public_resolver,
        )
    )

    with pytest.raises(ToolInputError) as error:
        await registry.execute(
            "http.request",
            {"url": "https://api.example.com/", "headers": {"Authorization": "Bearer secret"}},
        )

    assert error.value.code == "TOOL_INPUT_INVALID"
    assert "secret" not in str(error.value)


def test_readonly_sql_validation_rejects_writes() -> None:
    for query, code in [
        ("DELETE FROM sales", "SQL_NOT_READONLY"),
        ("SELECT 1; DROP TABLE sales", "SQL_MULTIPLE_STATEMENTS"),
        ("SELECT * FROM sales -- comment", "SQL_COMMENTS_NOT_ALLOWED"),
        ("PRAGMA table_info(sales)", "SQL_NOT_READONLY"),
        ("WITH x AS (SELECT 1) DELETE FROM sales", "SQL_FORBIDDEN_KEYWORD"),
        ("SELECT * INTO backup FROM sales", "SQL_FORBIDDEN_KEYWORD"),
        ("ATTACH DATABASE 'x.db' AS x", "SQL_NOT_READONLY"),
    ]:
        with pytest.raises(ToolError) as error:
            validate_readonly_sql(query)
        assert error.value.code == code, query


def test_readonly_sql_validation_accepts_a_select() -> None:
    assert validate_readonly_sql("SELECT product, units FROM sales;") == (
        "SELECT product, units FROM sales"
    )


async def test_readonly_sql_runs_against_the_demo_dataset(tmp_path: Path) -> None:
    path = ensure_demo_sales_db(str(tmp_path / "sales.db"))
    registry = ToolRegistry()
    registry.register(ReadOnlySqlTool(db_path=path))

    result = await registry.execute(
        "sql.query_readonly",
        {
            "query": (
                "SELECT product, SUM(units) AS units FROM sales "
                "GROUP BY product ORDER BY units DESC"
            )
        },
    )

    assert result["columns"] == ["product", "units"]
    assert result["rowCount"] == 3
    assert result["rows"][0] == ["Widget", 210]
    assert result["truncated"] is False


async def test_readonly_sql_reports_truncation(tmp_path: Path) -> None:
    path = ensure_demo_sales_db(str(tmp_path / "sales.db"))
    registry = ToolRegistry()
    registry.register(ReadOnlySqlTool(db_path=path))

    result = await registry.execute(
        "sql.query_readonly", {"query": "SELECT * FROM sales", "max_rows": 2}
    )

    assert result["rowCount"] == 2
    assert result["truncated"] is True


async def test_readonly_sql_reports_unknown_tables(tmp_path: Path) -> None:
    path = ensure_demo_sales_db(str(tmp_path / "sales.db"))
    registry = ToolRegistry()
    registry.register(ReadOnlySqlTool(db_path=path))

    with pytest.raises(ToolError) as error:
        await registry.execute("sql.query_readonly", {"query": "SELECT * FROM missing_table"})

    assert error.value.code == "SQL_UNKNOWN_RESOURCE"


async def test_web_search_is_honest_about_being_mock() -> None:
    registry = ToolRegistry()
    registry.register(WebSearchTool())

    result = await registry.execute("web.search", {"query": "agent workflows", "max_results": 2})

    assert result["live"] is False
    assert result["provider"] == "mock"
    assert len(result["results"]) == 2
    assert "fixture" in result["note"].lower()


async def test_default_registry_describes_its_tools(tmp_path: Path) -> None:
    registry = build_default_registry(sqlite_path=str(tmp_path / "sales.db"))

    described = registry.describe()

    assert [info.name for info in described] == [
        "browser.inspect",
        "code.execute",
        "demo.appointment_slots",
        "demo.order_status",
        "github.create_comment",
        "http.request",
        "orders.lookup",
        "slack.post_message",
        "sql.query_readonly",
        "support.create_handoff",
        "web.search",
    ]
    assert all(info.safety for info in described)
    assert {info.name for info in described if info.consequential} == {
        "code.execute",
        "github.create_comment",
        "slack.post_message",
    }
    assert "properties" in described[0].input_schema


async def test_compiler_accepts_the_new_tool_names(tmp_path: Path) -> None:
    registry = build_default_registry(sqlite_path=str(tmp_path / "sales.db"))
    graph = {
        "schemaVersion": "1",
        "name": "SQL workflow",
        "nodes": [
            {"id": "start", "type": "start"},
            {
                "id": "query",
                "type": "tool",
                "config": {"toolName": "sql.query_readonly", "arguments": {"query": "SELECT 1"}},
            },
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "query"},
            {"id": "e2", "source": "query", "target": "end"},
        ],
    }
    from agentforge_schema import validate_workflow_graph

    validation = validate_workflow_graph(graph)
    assert validation.graph is not None

    compiled = compile_workflow(validation.graph, registry=registry)
    assert "query" in compiled.plan.node_ids
    assert compiled.plan.node_types["query"] == "tool"
