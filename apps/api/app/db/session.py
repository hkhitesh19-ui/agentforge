"""Async engine and session wiring.

Creating an engine does not open a connection, so importing this module in
tests is safe even when Postgres is not running.

Tests run with `APP_ENV=test`, which swaps in NullPool. pytest-asyncio gives
each test its own event loop, and pooled asyncpg connections cannot be reused
across loops - NullPool keeps the suite deterministic instead of flaky.
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_settings = get_settings()

engine: AsyncEngine = create_async_engine(
    _settings.database_url,
    pool_pre_ping=True,
    poolclass=NullPool if _settings.app_env == "test" else None,
)

SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
