from httpx import AsyncClient


async def test_healthz_reports_service_metadata(client: AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "agentforge-api"


async def test_readyz_reports_live_dependency_checks(
    client: AsyncClient, services_ready: None
) -> None:
    response = await client.get("/readyz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"] == {"database": "ok", "redis": "ok"}
