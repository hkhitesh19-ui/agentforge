"""Parse a finished run's event stream into durable history rows.

The Redis stream is the live source of truth. Persisting a parsed copy in
Postgres keeps the trace after the Redis TTL, and parsing from events (rather
than trusting a summary) means steps and tool calls are reconstructed from what
actually happened.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agentforge_engine.queue import RunPayload


@dataclass
class ParsedHistory:
    duration_ms: int | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_history(events: list[dict[str, Any]]) -> ParsedHistory:
    parsed = ParsedHistory()
    pending_nodes: list[dict[str, Any]] = []
    pending_tools: list[dict[str, Any]] = []
    first_at: datetime | None = None
    last_at: datetime | None = None

    for event in events:
        at = _timestamp(event.get("at"))
        if at is not None:
            first_at = first_at or at
            last_at = at

        event_type = event.get("type")
        if event_type == "node_start":
            pending_nodes.append(
                {
                    "node_id": str(event.get("nodeId", "")),
                    "node_type": str(event.get("nodeType", "")),
                    "started_at": at,
                }
            )
        elif event_type == "node_end":
            node_id = str(event.get("nodeId", ""))
            match = next(
                (item for item in reversed(pending_nodes) if item["node_id"] == node_id), None
            )
            if match is not None:
                pending_nodes.remove(match)
            parsed.steps.append(
                {
                    "seq": len(parsed.steps),
                    "node_id": node_id,
                    "node_type": match["node_type"] if match else "",
                    "status": str(event.get("status", "ok")),
                    "started_at": match["started_at"] if match else None,
                    "duration_ms": int(event.get("durationMs", 0) or 0),
                    "summary": str(event.get("summary", "")),
                    "error_code": event.get("errorCode"),
                }
            )
        elif event_type == "tool_call":
            pending_tools.append({"tool_name": str(event.get("toolName", "")), "started_at": at})
        elif event_type == "tool_result":
            tool_name = str(event.get("toolName", ""))
            match = next(
                (item for item in reversed(pending_tools) if item["tool_name"] == tool_name),
                None,
            )
            if match is not None:
                pending_tools.remove(match)
            parsed.tool_calls.append(
                {
                    "seq": len(parsed.tool_calls),
                    "tool_name": tool_name,
                    "status": str(event.get("status", "ok")),
                    "duration_ms": int(event.get("durationMs", 0) or 0),
                }
            )

    if first_at is not None and last_at is not None:
        parsed.duration_ms = max(0, int((last_at - first_at).total_seconds() * 1000))
    return parsed


async def persist_run_history(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run: dict[str, Any],
    events: list[dict[str, Any]],
    payload: RunPayload,
) -> None:
    parsed = parse_history(events)
    run_id = str(run.get("runId") or payload.run_id)
    created_at = _timestamp(run.get("createdAt")) or datetime.now(UTC)
    updated_at = _timestamp(run.get("updatedAt")) or created_at
    finished = _timestamp(events[-1].get("at")) if events else updated_at

    async with session_factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO runs (
                    id, status, provider, model, workflow_id, version_id, session_id,
                    input, output, error, usage, duration_ms,
                    created_at, updated_at, finished_at
                ) VALUES (
                    :id, :status, :provider, :model,
                    CAST(:workflow_id AS uuid), CAST(:version_id AS uuid),
                    CAST(:session_id AS uuid),
                    CAST(:input AS jsonb), CAST(:output AS jsonb), CAST(:error AS jsonb),
                    CAST(:usage AS jsonb), :duration_ms,
                    :created_at, :updated_at, :finished_at
                )
                ON CONFLICT (id) DO UPDATE SET
                    status = EXCLUDED.status,
                    output = EXCLUDED.output,
                    error = EXCLUDED.error,
                    usage = EXCLUDED.usage,
                    duration_ms = EXCLUDED.duration_ms,
                    updated_at = EXCLUDED.updated_at,
                    finished_at = EXCLUDED.finished_at
                """
            ),
            {
                "id": run_id,
                "status": str(run.get("status", "unknown")),
                "provider": run.get("provider"),
                "model": run.get("model"),
                "workflow_id": payload.workflow_id,
                "version_id": payload.version_id,
                "session_id": payload.session_id,
                "input": json.dumps(payload.input, default=str),
                "output": json.dumps(run.get("output"), default=str),
                "error": json.dumps(run.get("error"), default=str)
                if run.get("error") is not None
                else None,
                "usage": json.dumps(run.get("usage"), default=str)
                if run.get("usage") is not None
                else None,
                "duration_ms": parsed.duration_ms,
                "created_at": created_at,
                "updated_at": updated_at,
                "finished_at": finished,
            },
        )

        await session.execute(text("DELETE FROM run_steps WHERE run_id = :id"), {"id": run_id})
        await session.execute(text("DELETE FROM run_tool_calls WHERE run_id = :id"), {"id": run_id})
        await session.execute(text("DELETE FROM run_events WHERE run_id = :id"), {"id": run_id})

        for step in parsed.steps:
            await session.execute(
                text(
                    """
                    INSERT INTO run_steps (
                        run_id, seq, node_id, node_type, status,
                        started_at, duration_ms, summary, error_code
                    ) VALUES (
                        :run_id, :seq, :node_id, :node_type, :status,
                        :started_at, :duration_ms, :summary, :error_code
                    )
                    """
                ),
                {"run_id": run_id, **step},
            )

        for call in parsed.tool_calls:
            await session.execute(
                text(
                    """
                    INSERT INTO run_tool_calls (run_id, seq, tool_name, status, duration_ms)
                    VALUES (:run_id, :seq, :tool_name, :status, :duration_ms)
                    """
                ),
                {"run_id": run_id, **call},
            )

        for seq, event in enumerate(events):
            await session.execute(
                text(
                    """
                    INSERT INTO run_events (run_id, seq, type, at, payload)
                    VALUES (:run_id, :seq, :type, :at, CAST(:payload AS jsonb))
                    """
                ),
                {
                    "run_id": run_id,
                    "seq": seq,
                    "type": str(event.get("type", "unknown")),
                    "at": _timestamp(event.get("at")),
                    "payload": json.dumps(event, default=str),
                },
            )

        await session.commit()
