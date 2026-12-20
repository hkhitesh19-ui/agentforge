from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient

from tests.cleanup import delete_new_rows, snapshot_ids

POLICY = (
    "Parental leave policy. Employees are entitled to 18 weeks of paid parental leave after "
    "the birth or adoption of a child. Requests must go to the people team 30 days ahead. "
    "Expense policy. Submit travel receipts within 30 days. Meals are reimbursed up to 40 euros. "
    "Security policy. Report phishing immediately and never share passwords or API keys. "
    "Remote work policy. Employees may work remotely three days per week with manager approval."
)


@pytest.fixture(autouse=True)
async def clean_content(services_ready: None) -> AsyncIterator[None]:
    documents = await snapshot_ids("documents")
    yield
    await delete_new_rows("documents", documents)


async def ingest(client: AsyncClient, title: str = "HR handbook") -> dict[str, Any]:
    response = await client.post("/api/v1/documents", json={"title": title, "content": POLICY})
    assert response.status_code == 201
    return dict(response.json())


async def test_ingests_and_lists_a_chunked_document(client: AsyncClient) -> None:
    created = await ingest(client)

    assert created["chunkCount"] >= 2
    listing = await client.get("/api/v1/documents")
    assert listing.status_code == 200
    assert any(item["id"] == created["id"] for item in listing.json())


async def test_search_returns_the_relevant_passage_with_a_source(client: AsyncClient) -> None:
    created = await ingest(client)

    response = await client.post(
        "/api/v1/documents/search",
        json={"query": "how many weeks of parental leave", "limit": 3},
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert results
    top = results[0]
    assert top["documentId"] == created["id"]
    assert top["title"] == "HR handbook"
    assert "parental leave" in top["content"].lower()
    assert top["score"] > 0


async def test_search_respects_the_limit(client: AsyncClient) -> None:
    await ingest(client)

    response = await client.post("/api/v1/documents/search", json={"query": "policy", "limit": 1})

    assert len(response.json()["results"]) == 1


async def test_search_rejects_an_empty_query(client: AsyncClient) -> None:
    response = await client.post("/api/v1/documents/search", json={"query": "", "limit": 3})

    assert response.status_code == 422


async def test_delete_removes_a_document_from_search(client: AsyncClient) -> None:
    created = await ingest(client, title="Temporary policy")

    deleted = await client.delete(f"/api/v1/documents/{created['id']}")
    assert deleted.status_code == 204

    response = await client.post(
        "/api/v1/documents/search", json={"query": "parental leave", "limit": 5}
    )
    assert all(hit["documentId"] != created["id"] for hit in response.json()["results"])
    assert (await client.delete(f"/api/v1/documents/{created['id']}")).status_code == 404
