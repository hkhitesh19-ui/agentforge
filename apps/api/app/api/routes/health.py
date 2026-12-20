"""Liveness and readiness endpoints.

`/healthz` proves the process is up. `/readyz` actually talks to Postgres and
Redis, so it is the one to use in deploy checks. Failures report the dependency
and a short reason, never a connection string.
"""

import logging

from fastapi import APIRouter, Response, status
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import engine

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "agentforge-api",
        "environment": settings.app_env,
    }


async def _check_database() -> bool:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001 - readiness must never raise
        logger.warning("database readiness check failed: %s", type(exc).__name__)
        return False


async def _check_redis() -> bool:
    client = Redis.from_url(get_settings().redis_url)
    try:
        await client.ping()
        return True
    except Exception as exc:  # noqa: BLE001 - readiness must never raise
        logger.warning("redis readiness check failed: %s", type(exc).__name__)
        return False
    finally:
        await client.aclose()


@router.get("/readyz")
async def readyz(response: Response) -> dict[str, object]:
    database_ok = await _check_database()
    redis_ok = await _check_redis()

    ready = database_ok and redis_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if ready else "degraded",
        "checks": {
            "database": "ok" if database_ok else "unavailable",
            "redis": "ok" if redis_ok else "unavailable",
        },
    }
