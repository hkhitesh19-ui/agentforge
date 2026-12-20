import json
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from httpx import AsyncClient

from tests.cleanup import delete_new_rows, snapshot_ids


@pytest.fixture(autouse=True)
async def clean_workflows(services_ready: None) -> AsyncIterator[None]:
    workflows = await snapshot_ids("workflows")
    yield
    await delete_new_rows("workflows", workflows)


async def test_lists_five_use_case_templates(client: AsyncClient) -> None:
    response = await client.get("/api/v1/templates")

    assert response.status_code == 200
    body = response.json()
    assert [item["useCase"] for item in body] == ["A", "B", "C", "D", "E"]
    assert all(item["status"] in {"runnable", "needs-configuration"} for item in body)
    review = next(item for item in body if item["useCase"] == "E")
    assert review["approvals"] == ["github.create_comment"]


async def test_every_template_graph_passes_the_shared_validator(client: AsyncClient) -> None:
    templates = (await client.get("/api/v1/templates")).json()

    for template in templates:
        validation = await client.post("/api/v1/workflows/validate", json=template["graph"])
        assert validation.status_code == 200, template["id"]
        assert validation.json()["ok"] is True, (template["id"], validation.json()["issues"])


async def test_import_creates_a_draft_without_publishing(client: AsyncClient) -> None:
    imported = await client.post("/api/v1/templates/shop-order-assistant/import", json={})

    assert imported.status_code == 201, imported.text
    body = imported.json()
    assert body["name"] == "Shop order assistant"
    assert [node["id"] for node in body["graph"]["nodes"]][0] == "start"

    listing = (await client.get("/api/v1/workflows")).json()
    saved = next(item for item in listing if item["id"] == body["id"])
    assert saved["publishedVersion"] is None
    assert saved["name"] == "Shop order assistant"


async def test_import_accepts_a_custom_name_and_rejects_unknown_ids(
    client: AsyncClient,
) -> None:
    named = await client.post(
        "/api/v1/templates/sales-report-assistant/import", json={"name": "Q4 sales"}
    )
    unknown = await client.post("/api/v1/templates/nope/import", json={})

    assert named.status_code == 201
    assert named.json()["name"] == "Q4 sales"
    assert unknown.status_code == 404
    assert unknown.json()["detail"]["code"] == "NOT_FOUND"


class _OrderStub(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        if self.path == "/orders/1001" and self.headers.get("authorization") == "Bearer test":
            body = json.dumps(
                {
                    "orderId": "1001",
                    "status": "shipped",
                    "carrier": "BlueDart",
                    "tracking": "BD-1",
                    "eta": "2026-12-22",
                }
            ).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        self.rfile.read(int(self.headers.get("content-length", "0")))
        self.send_response(201)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ticketId": "HND-STUB01", "queue": "support"}')

    def log_message(self, *args: Any) -> None:
        return


@pytest.fixture()
def order_stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OrderStub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("ORDER_API_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ORDER_API_TOKEN", "test")
    try:
        yield
    finally:
        server.shutdown()
        thread.join(timeout=5)


async def test_template_graphs_run_through_the_engine(
    client: AsyncClient, order_stub: None
) -> None:
    templates: list[dict[str, Any]] = (await client.get("/api/v1/templates")).json()
    shop = next(item for item in templates if item["id"] == "shop-order-assistant")
    sales = next(item for item in templates if item["id"] == "sales-report-assistant")

    shop_run = await client.post(
        "/api/v1/workflows/execute",
        json={
            "graph": shop["graph"],
            "input": {"question": "Where is order 1001?"},
        },
    )
    handoff_run = await client.post(
        "/api/v1/workflows/execute",
        json={
            "graph": shop["graph"],
            "input": {"question": "Where is order 9999?"},
        },
    )
    sales_run = await client.post(
        "/api/v1/workflows/execute",
        json={"graph": sales["graph"], "input": {"question": "top products"}},
    )

    assert shop_run.status_code == 200, shop_run.text
    assert shop_run.json()["status"] == "succeeded"
    assert [call["toolName"] for call in shop_run.json()["toolCalls"]] == ["orders.lookup"]
    assert handoff_run.json()["status"] == "succeeded"
    assert [call["toolName"] for call in handoff_run.json()["toolCalls"]] == [
        "orders.lookup",
        "support.create_handoff",
    ]
    assert sales_run.status_code == 200, sales_run.text
    assert sales_run.json()["status"] == "succeeded"
    assert sales_run.json()["toolCalls"][0]["toolName"] == "sql.query_readonly"
