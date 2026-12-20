"""Shared async Redis client.

One client per event loop. Production has a single loop, so this is one client
per process; the per-loop key exists because the test suite gives every test its
own loop, and a connection cannot be reused across loops.
"""

from __future__ import annotations

import asyncio
from typing import cast

from redis.asyncio import Redis

from app.core.config import get_settings

_clients: dict[asyncio.AbstractEventLoop, Redis] = {}


def get_redis() -> Redis:
    loop = asyncio.get_running_loop()
    for stale in [known for known in _clients if known.is_closed()]:
        _clients.pop(stale, None)
    client = _clients.get(loop)
    if client is None:
        client = cast(Redis, Redis.from_url(get_settings().redis_url))
        _clients[loop] = client
    return client


async def close_redis() -> None:
    loop = asyncio.get_running_loop()
    client = _clients.pop(loop, None)
    if client is not None:
        await client.aclose()
