"""Order lookup and support handoff tools.

Both call the bundled order service over HTTP. The base URL and bearer token
come from the environment (`ORDER_API_URL`, `ORDER_API_TOKEN`) and are never
written into a workflow graph, an event, a run record or a log line.

Lookup is read-only. Handoff creates an internal ticket; it is not an external
message, so it does not require approval.
"""

from __future__ import annotations

import os
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, model_validator

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolError

ORDER_ID_PATTERN = re.compile(r"\b(\d{3,12})\b")
MAX_RESPONSE_BYTES = 64 * 1024


class OrderLookupArgs(ToolInput):
    order_id: str | None = Field(default=None, min_length=1, max_length=64)
    question: str | None = Field(default=None, min_length=1, max_length=2_000)

    @model_validator(mode="after")
    def require_a_source(self) -> OrderLookupArgs:
        if not self.order_id and not self.question:
            raise ValueError("Provide order_id or question")
        return self


class HandoffArgs(ToolInput):
    question: str = Field(min_length=1, max_length=2_000)
    reason: str = Field(default="unresolved", min_length=1, max_length=200)
    order_id: str | None = Field(default=None, min_length=1, max_length=64)


def _base_url() -> str:
    url = os.environ.get("ORDER_API_URL", "").rstrip("/")
    if not url:
        raise ToolError(
            "The order service is not configured (ORDER_API_URL is required)",
            code="ORDER_NOT_CONFIGURED",
        )
    return url


def _headers() -> dict[str, str]:
    token = os.environ.get("ORDER_API_TOKEN", "")
    if not token:
        raise ToolError(
            "The order service token is not configured (ORDER_API_TOKEN is required)",
            code="ORDER_NOT_CONFIGURED",
        )
    return {"authorization": f"Bearer {token}"}


def _extract_order_id(question: str) -> str | None:
    match = ORDER_ID_PATTERN.search(question)
    return match.group(1) if match else None


class OrderLookupTool:
    name = "orders.lookup"
    description = (
        "Look up a shop order by id. Accepts an explicit order_id or a customer question "
        "containing the order number. Returns found=false when the order does not exist."
    )
    safety = (
        "Read-only GET against ORDER_API_URL with a bearer token from the environment. "
        "The token is never returned, logged or stored in the workflow."
    )
    consequential = False
    args_model: type[BaseModel] = OrderLookupArgs

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, OrderLookupArgs)
        order_id = arguments.order_id or _extract_order_id(arguments.question or "")
        if not order_id:
            return {"found": False, "reason": "no_order_id", "question": arguments.question}

        url = f"{_base_url()}/orders/{order_id}"
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(5.0),
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.get(url, headers=_headers())
        except httpx.HTTPError as exc:
            raise ToolError(
                f"The order service request failed with {type(exc).__name__}",
                code="ORDER_API_UNAVAILABLE",
            ) from exc

        if response.status_code == 404:
            return {"found": False, "reason": "not_found", "orderId": order_id}
        if response.status_code in {401, 403}:
            raise ToolError(
                "The order service rejected the configured token", code="ORDER_API_UNAUTHORIZED"
            )
        if response.status_code >= 400:
            raise ToolError(
                f"The order service returned HTTP {response.status_code}", code="ORDER_API_ERROR"
            )
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise ToolError("The order service response was too large", code="ORDER_API_ERROR")

        payload = response.json()
        return {
            "found": True,
            "orderId": payload.get("orderId", order_id),
            "status": payload.get("status"),
            "carrier": payload.get("carrier"),
            "tracking": payload.get("tracking"),
            "eta": payload.get("eta"),
        }


class SupportHandoffTool:
    name = "support.create_handoff"
    description = (
        "Create a support ticket so a person can follow up. Use when the order cannot be "
        "resolved automatically."
    )
    safety = (
        "Writes an internal ticket to ORDER_API_URL with a bearer token from the environment. "
        "No customer-facing message is sent."
    )
    consequential = False
    args_model: type[BaseModel] = HandoffArgs

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, HandoffArgs)
        payload = {
            "question": arguments.question,
            "reason": arguments.reason,
            "orderId": arguments.order_id,
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(5.0),
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    f"{_base_url()}/handoffs", json=payload, headers=_headers()
                )
        except httpx.HTTPError as exc:
            raise ToolError(
                f"The handoff request failed with {type(exc).__name__}",
                code="HANDOFF_UNAVAILABLE",
            ) from exc

        if response.status_code in {401, 403}:
            raise ToolError(
                "The order service rejected the configured token", code="ORDER_API_UNAUTHORIZED"
            )
        if response.status_code >= 400:
            raise ToolError(
                f"The handoff request returned HTTP {response.status_code}", code="HANDOFF_ERROR"
            )
        body = response.json()
        return {
            "status": "escalated",
            "ticketId": body.get("ticketId"),
            "queue": body.get("queue", "support"),
        }
