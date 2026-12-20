"""Deterministic demo tool.

Uses in-memory fixture data only: no network, no database, no filesystem. It
exists so a tool-calling workflow can run end to end in P1; real tools and their
safety controls are P4/P8 work.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.registry import ToolRegistry

DEMO_SLOTS: list[dict[str, str]] = [
    {"slot": "2026-12-21 09:00", "clinician": "Dr. Rao"},
    {"slot": "2026-12-21 11:30", "clinician": "Dr. Rao"},
    {"slot": "2026-12-22 14:00", "clinician": "Dr. Lin"},
]


DEMO_ORDERS: dict[str, str] = {
    "1001": "shipped",
    "1002": "processing",
    "1003": "cancelled",
}


class OrderStatusInput(ToolInput):
    order_id: str = Field(min_length=1, max_length=64)


class OrderStatusTool:
    name = "demo.order_status"
    description = (
        "Look up the status of a demo order by order id. Uses local fixture data; "
        "it is not connected to a real order system."
    )
    consequential = False
    safety = "Read-only fixture data held in memory. No network, database or filesystem access."
    args_model: type[BaseModel] = OrderStatusInput

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, OrderStatusInput)
        status = DEMO_ORDERS.get(arguments.order_id)
        if status is None:
            return {"found": False, "orderId": arguments.order_id}
        return {"found": True, "orderId": arguments.order_id, "status": status}


def build_demo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(OrderStatusTool())
    return registry


class AppointmentSlotsInput(ToolInput):
    clinician: str | None = Field(default=None, min_length=1, max_length=80)


class AppointmentSlotsTool:
    name = "demo.appointment_slots"
    description = (
        "List demo clinic appointment slots, optionally filtered by clinician. Uses local "
        "fixture data; it does not read a real calendar and cannot book an appointment."
    )
    consequential = False
    safety = (
        "Read-only fixture data held in memory. No network, database or filesystem access. "
        "Booking is not implemented."
    )
    args_model: type[BaseModel] = AppointmentSlotsInput

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, AppointmentSlotsInput)
        slots = [
            item
            for item in DEMO_SLOTS
            if arguments.clinician is None or item["clinician"] == arguments.clinician
        ]
        return {"slots": slots, "booked": False, "note": "Demo data; no booking was made."}
