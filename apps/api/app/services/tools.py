"""The registry used by the API for compile checks and tool tests."""

from __future__ import annotations

from agentforge_engine import ToolRegistry, build_default_registry
from agentforge_engine.documents import make_document_search

from app.db.session import SessionFactory


def default_registry() -> ToolRegistry:
    return build_default_registry(docs_search=make_document_search(SessionFactory))
