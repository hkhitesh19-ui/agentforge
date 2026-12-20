from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from order_service import main


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ORDER_DB_PATH", str(tmp_path / "orders.db"))
    monkeypatch.setenv("ORDER_API_TOKEN", "test-token")
    with TestClient(main.app) as test_client:
        yield test_client


def auth(token: str = "test-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_does_not_require_auth(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "auth": "configured"}


def test_lookup_requires_bearer_token(client: TestClient) -> None:
    assert client.get("/orders/1001").status_code == 401
    assert client.get("/orders/1001", headers=auth("wrong")).status_code == 401


def test_lookup_returns_seeded_order(client: TestClient) -> None:
    response = client.get("/orders/1001", headers=auth())
    assert response.status_code == 200
    assert response.json() == {
        "orderId": "1001",
        "status": "shipped",
        "carrier": "BlueDart",
        "tracking": "BD-4471-8821",
        "eta": "2026-12-22",
    }


def test_unknown_order_is_404(client: TestClient) -> None:
    assert client.get("/orders/9999", headers=auth()).status_code == 404


def test_handoff_is_persisted_and_listed(client: TestClient) -> None:
    created = client.post(
        "/handoffs",
        headers=auth(),
        json={"question": "where is order 9999", "reason": "order_not_found"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["ticketId"].startswith("HND-")
    assert body["queue"] == "support"

    listed = client.get("/handoffs", headers=auth())
    assert listed.status_code == 200
    assert [item["ticketId"] for item in listed.json()] == [body["ticketId"]]


def test_handoff_rejects_empty_question(client: TestClient) -> None:
    response = client.post("/handoffs", headers=auth(), json={"question": ""})
    assert response.status_code == 422


def test_service_fails_closed_without_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORDER_DB_PATH", str(tmp_path / "orders.db"))
    monkeypatch.setenv("ORDER_API_TOKEN", "")
    with TestClient(main.app) as test_client:
        assert test_client.get("/healthz").json()["auth"] == "missing"
        assert test_client.get("/orders/1001", headers=auth("")).status_code == 503
        assert test_client.post("/handoffs", json={"question": "hi"}).status_code == 503
