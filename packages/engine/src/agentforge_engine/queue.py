"""Redis-backed run queue, run status and event streams.

Jobs live in a list with a processing list (reliable-queue pattern): a worker
moves a job from `queue` to `processing`, and removes it only when the run ends.
On startup a worker requeues whatever is left in `processing`, which gives
at-least-once delivery for a single-worker deployment. Multiple workers would
need per-worker processing lists; that is documented as a limitation.

Events are stored in a Redis Stream per run, so a late subscriber can replay the
whole run and a reconnecting client can resume from `Last-Event-ID`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis

KEY_PREFIX = "agentforge"
QUEUE_KEY = f"{KEY_PREFIX}:runs:queue"
PROCESSING_KEY = f"{KEY_PREFIX}:runs:processing"
TTL_SECONDS = 24 * 60 * 60
EVENT_MAX_LEN = 5000

RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8_000)


class RunPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=64)
    graph: dict[str, Any]
    input: dict[str, Any] = Field(default_factory=dict)
    provider: str = "mock"
    model: str | None = None
    session_id: str | None = Field(default=None, max_length=64)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=40)
    workflow_id: str | None = Field(default=None, max_length=64)
    version_id: str | None = Field(default=None, max_length=64)
    approvals: list[str] = Field(default_factory=list, max_length=20)


def run_key(run_id: str) -> str:
    return f"{KEY_PREFIX}:run:{run_id}"


def events_key(run_id: str) -> str:
    return f"{KEY_PREFIX}:run:{run_id}:events"


def cancel_key(run_id: str) -> str:
    return f"{KEY_PREFIX}:run:{run_id}:cancel"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _as_str(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class RunStore:
    def __init__(self, redis: Redis) -> None:
        # redis-py types every command as `Awaitable[T] | T` because the same
        # class backs sync and async clients; `Any` keeps call sites readable.
        self._redis: Any = redis

    async def create_run(self, payload: RunPayload) -> None:
        key = run_key(payload.run_id)
        await self._redis.hset(
            key,
            mapping={
                "status": "queued",
                "provider": payload.provider,
                "model": payload.model or "",
                "workflowId": payload.workflow_id or "",
                "versionId": payload.version_id or "",
                "createdAt": _now(),
                "updatedAt": _now(),
            },
        )
        await self._redis.expire(key, TTL_SECONDS)

    async def enqueue(self, payload: RunPayload) -> None:
        await self._redis.lpush(QUEUE_KEY, payload.model_dump_json())

    async def dequeue(self, timeout: int = 5) -> str | None:
        item = await self._redis.blmove(QUEUE_KEY, PROCESSING_KEY, timeout, "LEFT", "RIGHT")
        return _as_str(item) if item is not None else None

    async def ack(self, raw_payload: str) -> None:
        await self._redis.lrem(PROCESSING_KEY, 1, raw_payload)

    async def requeue_processing(self) -> int:
        moved = 0
        while True:
            item = await self._redis.lmove(PROCESSING_KEY, QUEUE_KEY, "RIGHT", "LEFT")
            if item is None:
                return moved
            moved += 1

    async def set_status(
        self,
        run_id: str,
        status: RunStatus,
        *,
        output: Any = None,
        error: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> None:
        key = run_key(run_id)
        mapping: dict[str, str] = {"status": status, "updatedAt": _now()}
        if output is not None:
            mapping["output"] = json.dumps(output, default=str)
        if error is not None:
            mapping["error"] = json.dumps(error, default=str)
        if usage is not None:
            mapping["usage"] = json.dumps(usage, default=str)
        await self._redis.hset(key, mapping=mapping)
        await self._redis.expire(key, TTL_SECONDS)

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        raw = await self._redis.hgetall(run_key(run_id))
        if not raw:
            return None
        decoded = {_as_str(key): _as_str(value) for key, value in raw.items()}
        result: dict[str, Any] = {
            "runId": run_id,
            "status": decoded.get("status", "unknown"),
            "provider": decoded.get("provider") or None,
            "model": decoded.get("model") or None,
            "workflowId": decoded.get("workflowId") or None,
            "versionId": decoded.get("versionId") or None,
            "createdAt": decoded.get("createdAt"),
            "updatedAt": decoded.get("updatedAt"),
            "output": json.loads(decoded["output"]) if "output" in decoded else None,
            "usage": json.loads(decoded["usage"]) if "usage" in decoded else None,
            "error": json.loads(decoded["error"]) if "error" in decoded else None,
        }
        return result

    async def append_event(self, run_id: str, event: dict[str, Any]) -> str:
        key = events_key(run_id)
        entry_id = await self._redis.xadd(
            key, {"data": json.dumps(event, default=str)}, maxlen=EVENT_MAX_LEN, approximate=True
        )
        await self._redis.expire(key, TTL_SECONDS)
        return _as_str(entry_id)

    async def read_events(
        self,
        run_id: str,
        *,
        last_id: str = "0",
        block_ms: int = 1000,
        count: int = 100,
    ) -> list[tuple[str, dict[str, Any]]]:
        response = await self._redis.xread(
            {events_key(run_id): last_id}, count=count, block=block_ms
        )
        if not response:
            return []
        entries: list[tuple[str, dict[str, Any]]] = []
        for _stream, items in response:
            for entry_id, fields in items:
                payload = fields.get(b"data") or fields.get("data")
                if payload is None:
                    continue
                entries.append((_as_str(entry_id), json.loads(_as_str(payload))))
        return entries

    async def request_cancel(self, run_id: str) -> None:
        await self._redis.set(cancel_key(run_id), "1", ex=TTL_SECONDS)

    async def is_cancelled(self, run_id: str) -> bool:
        return bool(await self._redis.exists(cancel_key(run_id)))
