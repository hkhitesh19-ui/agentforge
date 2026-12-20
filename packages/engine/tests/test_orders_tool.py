"""Order tools and the shop order template, against a fake order API."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from agentforge_schema import validate_workflow_graph

from agentforge_engine.compiler import compile_workflow
from agentforge_engine.llm.mock import MockLlm, text_response
from agentforge_engine.templates import template_by_id
from agentforge_engine.tools.defaults import build_default_registry
from agentforge_engine.tools.orders import OrderLookupArgs, OrderLookupTool, SupportHandoffTool
from agentforge_engine.tools.registry import ToolError


@pytest.fixture()
def order_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORDER_API_URL", "http://orders.test")
    monkeypatch.setenv("ORDER_API_TOKEN", "test-token")


def transport(handler: Any) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


async def test_lookup_sends_bearer_token_and_maps_fields(order_env: None) -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization", "")
        seen["path"] = request.url.path
        return httpx.Response(
            200,
            json={
                "orderId": "1001",
                "status": "shipped",
                "carrier": "BlueDart",
                "tracking": "BD-1",
                "eta": "2026-12-22",
            },
        )

    result = await OrderLookupTool(transport=transport(handler)).run(
        OrderLookupArgs(question="Where is order 1001?")
    )

    assert seen == {"auth": "Bearer test-token", "path": "/orders/1001"}
    assert result == {
        "found": True,
        "orderId": "1001",
        "status": "shipped",
        "carrier": "BlueDart",
        "tracking": "BD-1",
        "eta": "2026-12-22",
    }


async def test_lookup_returns_not_found_instead_of_raising(order_env: None) -> None:
    tool = OrderLookupTool(transport=transport(lambda request: httpx.Response(404)))
    assert await tool.run(OrderLookupArgs(order_id="9999")) == {
        "found": False,
        "reason": "not_found",
        "orderId": "9999",
    }


async def test_lookup_without_an_order_number_asks_for_one(order_env: None) -> None:
    tool = OrderLookupTool(transport=transport(lambda request: httpx.Response(500)))
    result = await tool.run(OrderLookupArgs(question="my parcel is late"))
    assert result["found"] is False
    assert result["reason"] == "no_order_id"


async def test_lookup_maps_rejected_token_to_a_stable_error(order_env: None) -> None:
    tool = OrderLookupTool(transport=transport(lambda request: httpx.Response(401)))
    with pytest.raises(ToolError) as caught:
        await tool.run(OrderLookupArgs(order_id="1001"))
    assert caught.value.code == "ORDER_API_UNAUTHORIZED"


async def test_lookup_requires_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORDER_API_URL", raising=False)
    tool = OrderLookupTool(transport=transport(lambda request: httpx.Response(200)))
    with pytest.raises(ToolError) as caught:
        await tool.run(OrderLookupArgs(order_id="1001"))
    assert caught.value.code == "ORDER_NOT_CONFIGURED"


async def test_handoff_posts_question_and_returns_ticket(order_env: None) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"ticketId": "HND-ABC123", "queue": "support"})

    result = await SupportHandoffTool(transport=transport(handler)).run(
        SupportHandoffTool.args_model(question="where is order 9999", reason="order_not_found")
    )

    assert bodies == [
        {"question": "where is order 9999", "reason": "order_not_found", "orderId": None}
    ]
    assert result == {"status": "escalated", "ticketId": "HND-ABC123", "queue": "support"}


async def test_handoff_surfaces_server_errors(order_env: None) -> None:
    tool = SupportHandoffTool(transport=transport(lambda request: httpx.Response(500)))
    with pytest.raises(ToolError) as caught:
        await tool.run(tool.args_model(question="hi"))
    assert caught.value.code == "HANDOFF_ERROR"


def _compiled_shop_order() -> Any:
    template = template_by_id("shop-order-assistant")
    assert template is not None
    validated = validate_workflow_graph(template.graph)
    assert validated.ok, validated.issues
    assert validated.graph is not None
    registry = build_default_registry(
        http_transport=transport(_order_handler),
    )
    return compile_workflow(validated.graph, registry=registry)


def _order_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/orders/1001":
        return httpx.Response(
            200,
            json={
                "orderId": "1001",
                "status": "shipped",
                "carrier": "BlueDart",
                "tracking": "BD-4471-8821",
                "eta": "2026-12-22",
            },
        )
    if request.url.path == "/orders/9999":
        return httpx.Response(404)
    if request.url.path == "/handoffs":
        return httpx.Response(201, json={"ticketId": "HND-TEST01", "queue": "support"})
    return httpx.Response(500)


async def test_shop_template_answers_a_known_order(order_env: None) -> None:
    compiled = _compiled_shop_order()
    adapter = MockLlm([text_response("Order 1001 has shipped with BlueDart.")])

    result = await compiled.run({"question": "Where is order 1001?"}, adapter)

    assert result.status == "succeeded", result.error
    assert [step.node_id for step in result.steps] == ["start", "lookup", "check", "answer", "end"]
    assert [call.tool_name for call in result.tool_calls] == ["orders.lookup"]
    assert result.output == {"text": "Order 1001 has shipped with BlueDart."}
    prompt = "\n".join(message.content or "" for message in adapter.calls[0])
    assert "Tool result from the previous step" in prompt
    assert "BD-4471-8821" in prompt


async def test_shop_template_hands_unknown_orders_to_a_person(order_env: None) -> None:
    compiled = _compiled_shop_order()
    adapter = MockLlm([text_response("I created ticket HND-TEST01 for you.")])

    result = await compiled.run({"question": "Where is order 9999?"}, adapter)

    assert result.status == "succeeded", result.error
    assert [step.node_id for step in result.steps] == [
        "start",
        "lookup",
        "check",
        "handoff",
        "handoff_reply",
        "end",
    ]
    assert [call.tool_name for call in result.tool_calls] == [
        "orders.lookup",
        "support.create_handoff",
    ]
    prompt = "\n".join(message.content or "" for message in adapter.calls[0])
    assert "HND-TEST01" in prompt
