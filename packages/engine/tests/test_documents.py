from collections.abc import Sequence
from typing import Any

import pytest
from agentforge_schema import validate_workflow_graph

from agentforge_engine.compiler import compile_workflow
from agentforge_engine.documents import chunk_text, embed_text
from agentforge_engine.llm.base import ChatMessage, LlmResponse, ToolSpec
from agentforge_engine.tools.defaults import build_default_registry
from agentforge_engine.tools.docs import DocsSearchTool
from agentforge_engine.tools.registry import ToolRegistry

POLICY = (
    "Parental leave policy. Employees are entitled to 18 weeks of paid parental leave "
    "after the birth or adoption of a child. Requests must be submitted to the people "
    "team at least 30 days before the planned start date. Parental leave can be taken "
    "in up to three separate blocks within the first two years. "
    "Expense policy. Travel expenses must be submitted within 30 days with receipts. "
    "Meals are reimbursed up to 40 euros per day. "
    "Security policy. Report suspected phishing to the security team immediately. "
    "Never share passwords or API keys in chat or email. "
    "Remote work policy. Employees may work remotely up to three days per week with "
    "manager approval. Core collaboration hours are 10:00 to 15:00 local time."
)


def dot(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def test_chunking_produces_bounded_overlapping_chunks() -> None:
    chunks = chunk_text(POLICY, size=120, overlap=30)

    assert len(chunks) >= 3
    assert all(0 < len(chunk) <= 120 for chunk in chunks)
    assert "Parental leave" in chunks[0]


def test_chunking_keeps_short_text_whole() -> None:
    assert chunk_text("Short policy.") == ["Short policy."]
    assert chunk_text("   ") == []


def test_chunking_rejects_impossible_overlap() -> None:
    with pytest.raises(ValueError):
        chunk_text("text", size=10, overlap=10)


def test_embeddings_are_deterministic_and_normalised() -> None:
    first = embed_text("parental leave policy")
    second = embed_text("parental leave policy")

    assert first == second
    assert len(first) == 256
    assert dot(first, first) == pytest.approx(1.0, abs=1e-6)


def test_related_text_scores_higher_than_unrelated_text() -> None:
    query = embed_text("how long is parental leave")

    related = dot(query, embed_text("Employees are entitled to 18 weeks of paid parental leave"))
    unrelated = dot(query, embed_text("quarterly revenue targets for the sales team"))

    assert related > unrelated


async def test_docs_tool_returns_passages_from_its_search() -> None:
    calls: list[tuple[str, int]] = []

    async def search(query: str, limit: int) -> list[dict[str, Any]]:
        calls.append((query, limit))
        return [
            {
                "chunk_id": "c1",
                "document_id": "d1",
                "title": "HR handbook",
                "chunk_index": 0,
                "content": "Employees are entitled to 18 weeks of paid parental leave.",
                "score": 0.82,
            }
        ]

    registry = ToolRegistry()
    registry.register(DocsSearchTool(search=search))

    result = await registry.execute("docs.search", {"query": "parental leave", "limit": 2})

    assert calls == [("parental leave", 2)]
    assert result["results"][0]["title"] == "HR handbook"
    assert result["results"][0]["score"] == 0.82


def test_default_registry_includes_docs_only_when_configured() -> None:
    async def search(query: str, limit: int) -> list[dict[str, Any]]:
        return []

    without = build_default_registry()
    with_docs = build_default_registry(docs_search=search)

    assert "docs.search" not in without.names()
    assert "docs.search" in with_docs.names()


class RecordingAdapter:
    provider = "recording"
    model = "recording-1"

    def __init__(self) -> None:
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
        return LlmResponse(content="ok", provider=self.provider, model=self.model)


async def test_session_history_is_seeded_before_the_current_input() -> None:
    graph = {
        "schemaVersion": "1",
        "name": "History check",
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "answer", "type": "llm", "config": {"model": "recording-1"}},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "answer"},
            {"id": "e2", "source": "answer", "target": "end"},
        ],
    }
    validation = validate_workflow_graph(graph)
    assert validation.graph is not None
    compiled = compile_workflow(validation.graph, registry=ToolRegistry())
    adapter = RecordingAdapter()

    await compiled.run(
        {"question": "and the second question?"},
        adapter,
        initial_messages=[
            ChatMessage(role="user", content="first question"),
            ChatMessage(role="assistant", content="first answer"),
        ],
    )

    sent = adapter.calls[0]
    assert [message.role for message in sent] == ["user", "assistant", "user"]
    assert sent[0].content == "first question"
    assert sent[1].content == "first answer"
    assert "and the second question?" in (sent[2].content or "")
