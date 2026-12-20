from __future__ import annotations

import json
from collections.abc import Sequence

import httpx
import pytest
from agentforge_schema import validate_workflow_graph

from agentforge_engine.compiler import compile_workflow
from agentforge_engine.llm.base import ChatMessage, LlmResponse, ToolCall, ToolSpec
from agentforge_engine.tools.browser import BrowserInspectArgs, BrowserInspectTool
from agentforge_engine.tools.defaults import build_default_registry


class _FakeAdapter:
    provider = "mock"
    model = "fake-jd-test"

    def __init__(self, responses: list[LlmResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[ChatMessage]] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmResponse:
        self.calls.append(list(messages))
        return self._responses.pop(0)


@pytest.mark.asyncio
async def test_sub_agent_compiles_and_executes_with_tool_call() -> None:
    raw = {
        "schemaVersion": "1",
        "name": "jd-feature-test",
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {
                "id": "specialist",
                "type": "sub_agent",
                "config": {
                    "instructions": "Verify order 1001 using demo.order_status.",
                    "tools": ["demo.order_status"],
                    "maxSteps": 2,
                },
            },
            {"id": "end", "type": "end", "config": {}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "specialist"},
            {"id": "e2", "source": "specialist", "target": "end"},
        ],
    }
    vr = validate_workflow_graph(raw)
    assert vr.ok and vr.graph is not None
    compiled = compile_workflow(vr.graph, registry=build_default_registry())
    adapter = _FakeAdapter(
        [
            LlmResponse(
                content=None,
                tool_calls=(
                    ToolCall(id="tc1", name="demo.order_status", arguments={"orderId": "1001"}),
                ),
            ),
            LlmResponse(content="Order 1001 is shipped via BlueDart."),
        ]
    )
    res = await compiled.run(adapter=adapter, workflow_input={"question": "Check 1001"})
    assert res.status == "succeeded"
    assert res.output["subAgent"] == "specialist"
    assert "BlueDart" in res.output["text"]
    assert len(res.tool_calls) == 1


@pytest.mark.asyncio
async def test_plan_and_execute_llm_pattern() -> None:
    raw = {
        "schemaVersion": "1",
        "name": "jd-feature-test",
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {
                "id": "planner",
                "type": "llm",
                "config": {
                    "pattern": "plan_execute",
                    "systemPrompt": "Answer using plan_execute.",
                    "tools": ["demo.order_status"],
                },
            },
            {"id": "end", "type": "end", "config": {}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "planner"},
            {"id": "e2", "source": "planner", "target": "end"},
        ],
    }
    vr = validate_workflow_graph(raw)
    assert vr.ok and vr.graph is not None
    compiled = compile_workflow(vr.graph, registry=build_default_registry())
    adapter = _FakeAdapter(
        [
            LlmResponse(content="1. Lookup order 1001\n2. Summarize status"),
            LlmResponse(content="Plan executed: Order 1001 shipped."),
        ]
    )
    res = await compiled.run(adapter=adapter, workflow_input={"question": "Where is 1001?"})
    assert res.status == "succeeded"
    assert len(adapter.calls) == 2
    assert any("Follow this execution plan" in (m.content or "") for m in adapter.calls[1])


@pytest.mark.asyncio
async def test_browser_inspect_tool_forwards_to_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BROWSER_SANDBOX_URL", "http://browser-sandbox:8150")
    monkeypatch.setenv("SANDBOX_TOKEN", "test-token")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-token"
        payload = json.loads(request.content.decode())
        assert payload["url"] == "https://customerpilot.in"
        return httpx.Response(
            200,
            json={
                "url": "https://customerpilot.in",
                "status": 200,
                "title": "CustomerPilot",
                "textExcerpt": "OK",
            },
        )

    tool = BrowserInspectTool(transport=httpx.MockTransport(handler))
    out = await tool.execute(BrowserInspectArgs(url="https://customerpilot.in"))
    assert out["status"] == 200
    assert out["title"] == "CustomerPilot"


def test_sub_agent_rejects_missing_config() -> None:
    raw = {
        "schemaVersion": "1",
        "name": "jd-feature-test",
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {"id": "specialist", "type": "sub_agent", "config": {}},
            {"id": "end", "type": "end", "config": {}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "specialist"},
            {"id": "e2", "source": "specialist", "target": "end"},
        ],
    }
    vr = validate_workflow_graph(raw)
    assert vr.ok and vr.graph is not None
    with pytest.raises(Exception) as exc_info:
        compile_workflow(vr.graph, registry=build_default_registry())
    assert getattr(exc_info.value, "code", None) == "SUB_AGENT_CONFIG_REQUIRED"


@pytest.mark.asyncio
async def test_sub_agent_enforces_step_limit() -> None:
    raw = {
        "schemaVersion": "1",
        "name": "jd-feature-test",
        "nodes": [
            {"id": "start", "type": "start", "config": {}},
            {
                "id": "specialist",
                "type": "sub_agent",
                "config": {
                    "instructions": "Loop tool calls",
                    "tools": ["demo.order_status"],
                    "maxSteps": 1,
                },
            },
            {"id": "end", "type": "end", "config": {}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "specialist"},
            {"id": "e2", "source": "specialist", "target": "end"},
        ],
    }
    vr = validate_workflow_graph(raw)
    assert vr.ok and vr.graph is not None
    compiled = compile_workflow(vr.graph, registry=build_default_registry())
    tc = ToolCall(id="tc1", name="demo.order_status", arguments={"orderId": "1001"})
    adapter = _FakeAdapter(
        [
            LlmResponse(content=None, tool_calls=(tc,)),
            LlmResponse(content=None, tool_calls=(tc,)),
        ]
    )
    res = await compiled.run(adapter=adapter, workflow_input={"question": "Check 1001"})
    assert res.status == "failed"
    assert res.error is not None and res.error.code == "SUB_AGENT_STEP_LIMIT"
