"""The default tool set used by the API and worker."""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from agentforge_engine.documents import SearchCallable
from agentforge_engine.tools.browser import BrowserInspectTool
from agentforge_engine.tools.demo import AppointmentSlotsTool, OrderStatusTool
from agentforge_engine.tools.docs import DocsSearchTool
from agentforge_engine.tools.github import GitHubCommentTool
from agentforge_engine.tools.http import HttpRequestTool, Resolver
from agentforge_engine.tools.orders import OrderLookupTool, SupportHandoffTool
from agentforge_engine.tools.registry import ToolRegistry
from agentforge_engine.tools.sandbox import CodeExecuteTool
from agentforge_engine.tools.slack import SlackWebhookTool
from agentforge_engine.tools.sql import ReadOnlySqlTool
from agentforge_engine.tools.web_search import WebSearchTool


def build_default_registry(
    *,
    sqlite_path: str | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    resolver: Resolver | None = None,
    docs_search: SearchCallable | None = None,
) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(OrderStatusTool())
    registry.register(AppointmentSlotsTool())
    registry.register(HttpRequestTool(transport=http_transport, resolver=resolver))
    registry.register(ReadOnlySqlTool(db_path=sqlite_path))
    registry.register(WebSearchTool())
    registry.register(CodeExecuteTool())
    registry.register(BrowserInspectTool(transport=http_transport))
    registry.register(SlackWebhookTool())
    registry.register(GitHubCommentTool())
    registry.register(OrderLookupTool(transport=http_transport))
    registry.register(SupportHandoffTool(transport=http_transport))
    if docs_search is not None:
        registry.register(DocsSearchTool(search=docs_search))
    return registry


def registry_names(registry: ToolRegistry) -> Sequence[str]:
    return registry.names()
