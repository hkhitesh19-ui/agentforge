"""Web search adapter.

No live search provider is configured in this build, so the tool returns a
deterministic fixture and says so with `live: false`. A real provider can be
added behind the same interface once a key is available and tested.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agentforge_engine.tools.base import ToolInput

MOCK_RESULTS: tuple[dict[str, str], ...] = (
    {
        "title": "AgentForge documentation (fixture)",
        "url": "https://example.com/agentforge/docs",
        "snippet": "Fixture result. No live search provider is configured in this build.",
    },
    {
        "title": "Workflow design notes (fixture)",
        "url": "https://example.com/agentforge/workflows",
        "snippet": "Fixture result describing nodes, edges and validation.",
    },
    {
        "title": "Tool safety checklist (fixture)",
        "url": "https://example.com/agentforge/tool-safety",
        "snippet": "Fixture result describing SSRF and read-only SQL protections.",
    },
)


class WebSearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=200)
    max_results: int = Field(default=3, ge=1, le=5)


class WebSearchTool:
    name = "web.search"
    description = (
        "Search the web. This build has no live provider: it returns deterministic "
        "fixture results and marks live=false."
    )
    consequential = False
    safety = "Mock adapter. No outbound requests; results are fixed fixtures."
    args_model: type[BaseModel] = WebSearchInput

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, WebSearchInput)
        return {
            "live": False,
            "provider": "mock",
            "query": arguments.query,
            "results": list(MOCK_RESULTS[: arguments.max_results]),
            "note": "No live search provider is configured; these results are fixtures.",
        }
