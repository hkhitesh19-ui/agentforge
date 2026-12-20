from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from sandbox.main import app


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setenv("SANDBOX_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "test-token")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://sandbox") as http:
        yield http


async def test_health_is_open() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://sandbox") as http:
        response = await http.get("/healthz")

    assert response.status_code == 200


async def test_execute_requires_the_shared_token(client: AsyncClient) -> None:
    missing = await client.post("/execute", json={"code": "print(1)"})
    wrong = await client.post(
        "/execute", json={"code": "print(1)"}, headers={"X-Sandbox-Token": "nope"}
    )

    assert missing.status_code == 401
    assert wrong.status_code == 401


async def test_execute_runs_code_with_a_valid_token(client: AsyncClient) -> None:
    response = await client.post(
        "/execute",
        json={"code": "print(6 * 7)", "timeoutSeconds": 1},
        headers={"X-Sandbox-Token": "test-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["stdout"].strip() == "42"
    assert body["exitCode"] == 0
    assert body["timedOut"] is False


async def test_rejects_unknown_fields_and_oversized_code(client: AsyncClient) -> None:
    extra = await client.post(
        "/execute",
        json={"code": "print(1)", "memoryMb": 4096},
        headers={"X-Sandbox-Token": "test-token"},
    )
    long_code = await client.post(
        "/execute",
        json={"code": "print(1)\n" * 500},
        headers={"X-Sandbox-Token": "test-token"},
    )

    assert extra.status_code == 422
    assert long_code.status_code == 422


async def test_disabled_sandbox_refuses_to_execute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SANDBOX_ENABLED", "false")
    monkeypatch.setenv("SANDBOX_TOKEN", "test-token")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://sandbox") as http:
        response = await http.post(
            "/execute",
            json={"code": "print(1)"},
            headers={"X-Sandbox-Token": "test-token"},
        )

    assert response.status_code == 503
