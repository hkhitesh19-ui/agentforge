from typing import Any

import pytest
from pydantic import BaseModel

from agentforge_engine.tools.base import ToolInput
from agentforge_engine.tools.demo import OrderStatusTool, build_demo_registry
from agentforge_engine.tools.registry import (
    ToolExecutionError,
    ToolInputError,
    ToolRegistry,
    UnknownTool,
)


async def test_demo_tool_returns_fixture_data() -> None:
    registry = build_demo_registry()

    result = await registry.execute("demo.order_status", {"order_id": "1001"})

    assert result == {"found": True, "orderId": "1001", "status": "shipped"}


async def test_demo_tool_reports_unknown_orders_without_failing() -> None:
    registry = build_demo_registry()

    result = await registry.execute("demo.order_status", {"order_id": "9999"})

    assert result == {"found": False, "orderId": "9999"}


async def test_unknown_tool_is_rejected() -> None:
    registry = build_demo_registry()

    with pytest.raises(UnknownTool) as error:
        await registry.execute("nope", {})

    assert error.value.code == "UNKNOWN_TOOL"


async def test_missing_argument_is_rejected_before_the_handler_runs() -> None:
    registry = build_demo_registry()

    with pytest.raises(ToolInputError) as error:
        await registry.execute("demo.order_status", {})

    assert error.value.code == "TOOL_INPUT_INVALID"
    assert "order_id" in str(error.value)


async def test_unexpected_argument_is_rejected_and_value_is_not_echoed() -> None:
    registry = build_demo_registry()

    with pytest.raises(ToolInputError) as error:
        await registry.execute(
            "demo.order_status", {"order_id": "1001", "api_key": "sk-should-not-leak"}
        )

    assert "api_key" in str(error.value)
    assert "sk-should-not-leak" not in str(error.value)


async def test_wrong_argument_type_is_rejected() -> None:
    registry = build_demo_registry()

    with pytest.raises(ToolInputError):
        await registry.execute("demo.order_status", {"order_id": 123})


async def test_handler_failure_is_normalised() -> None:
    class ExplodingInput(ToolInput):
        pass

    class ExplodingTool:
        name = "test.explode"
        description = "Always fails"
        safety = "Test double; no external access."
        consequential = False
        args_model: type[BaseModel] = ExplodingInput

        async def run(self, arguments: Any) -> dict[str, Any]:
            raise RuntimeError("internal detail that must not leak")

    registry = ToolRegistry()
    registry.register(ExplodingTool())

    with pytest.raises(ToolExecutionError) as error:
        await registry.execute("test.explode", {})

    assert error.value.code == "TOOL_ERROR"
    assert "RuntimeError" in str(error.value)
    assert "internal detail" not in str(error.value)


def test_tool_specs_include_a_json_schema() -> None:
    registry = build_demo_registry()

    spec = registry.spec("demo.order_status")

    assert spec.name == "demo.order_status"
    assert spec.parameters["type"] == "object"
    assert "order_id" in spec.parameters["properties"]


def test_duplicate_registration_is_rejected() -> None:
    registry = ToolRegistry()
    registry.register(OrderStatusTool())

    with pytest.raises(ValueError):
        registry.register(OrderStatusTool())
