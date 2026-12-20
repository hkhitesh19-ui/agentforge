"""Document retrieval tool backed by pgvector."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agentforge_engine.documents import SearchCallable
from agentforge_engine.tools.base import ToolInput


class DocsSearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=4, ge=1, le=10)


class DocsSearchTool:
    name = "docs.search"
    description = (
        "Search the documents ingested through AgentForge and return the closest "
        "passages with their document title and score."
    )
    consequential = False
    safety = (
        "Read-only retrieval over documents stored by this deployment. Returns stored "
        "text only; no filesystem or network access."
    )
    args_model: type[BaseModel] = DocsSearchInput

    def __init__(self, search: SearchCallable) -> None:
        self._search = search

    async def run(self, arguments: Any) -> dict[str, Any]:
        assert isinstance(arguments, DocsSearchInput)
        results = await self._search(arguments.query, arguments.limit)
        return {"query": arguments.query, "results": results}
