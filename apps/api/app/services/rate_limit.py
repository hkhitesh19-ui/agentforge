"""Fixed-window rate limiting backed by Redis.

A fixed window can allow a burst across a boundary. It is simple, atomic per
request and good enough for a public demo endpoint; a sliding window or token
bucket would smooth the boundary if that mattered.
"""

from __future__ import annotations

import time

from redis.asyncio import Redis

WINDOW_SECONDS = 60


async def hit(redis: Redis, bucket: str, limit: int) -> tuple[bool, int]:
    window = int(time.time() // WINDOW_SECONDS)
    key = f"agentforge:ratelimit:{bucket}:{window}"
    count = int(await redis.incr(key))
    if count == 1:
        await redis.expire(key, WINDOW_SECONDS * 2)
    return count <= limit, max(0, limit - count)
