from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

# Must be set before app.core.config is imported so the engine uses NullPool.
os.environ.setdefault("APP_ENV", "test")
# Tests use a dedicated Redis database so a running dev worker cannot steal jobs.
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")

from agentforge_engine.queue import PROCESSING_KEY, QUEUE_KEY
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import engine
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = REPO_ROOT / "packages" / "shared-schema" / "fixtures"


@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    def _load(relative_path: str) -> Any:
        return json.loads((FIXTURES_DIR / relative_path).read_text(encoding="utf-8"))

    return _load


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


async def services_reachable() -> bool:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - a skip decision, not error handling
        return False

    redis = Redis.from_url(get_settings().redis_url)
    try:
        await redis.ping()
    except Exception:  # noqa: BLE001
        return False
    finally:
        await redis.aclose()
    return True


@pytest.fixture
async def services_ready() -> None:
    if not await services_reachable():
        pytest.skip("Postgres/Redis not reachable - start the docker compose services")


@pytest.fixture
async def db_session(services_ready: None) -> AsyncIterator[AsyncSession]:
    """Session bound to an outer transaction that is always rolled back."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


@pytest.fixture
async def redis_client(services_ready: None) -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url)
    await client.delete(QUEUE_KEY, PROCESSING_KEY)
    try:
        yield client
    finally:
        await client.delete(QUEUE_KEY, PROCESSING_KEY)
        await client.aclose()
