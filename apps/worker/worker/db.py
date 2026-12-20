"""Async database access for session recording and document retrieval.

The worker is a long-running process, so it keeps a pooled engine. NullPool is
not needed here: one event loop owns the connections for the process lifetime.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from worker.settings import WorkerSettings

_settings = WorkerSettings()
engine = create_async_engine(_settings.database_url, pool_pre_ping=True)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)
