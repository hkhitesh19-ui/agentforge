"""Append finished turns to a session transcript.

Only successful runs are recorded. The transcript is capped at 50 messages so a
session stays bounded without a separate compaction job.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from agentforge_engine import RunPayload, RunResult
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

MAX_TRANSCRIPT_MESSAGES = 50


def input_text(payload: RunPayload) -> str:
    for key in ("question", "message", "text", "input"):
        value = payload.input.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:4_000]
    return json.dumps(payload.input, sort_keys=True, default=str)[:4_000] or "{}"


def output_text(result: RunResult) -> str:
    output = result.output
    if isinstance(output, dict):
        for key in ("text", "answer", "output", "result"):
            value = output.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:4_000]
    if isinstance(output, str) and output.strip():
        return output.strip()[:4_000]
    if output is None:
        return ""
    return json.dumps(output, sort_keys=True, default=str)[:4_000]


async def record_session_turn(
    session_factory: async_sessionmaker[AsyncSession],
    result: RunResult,
    payload: RunPayload,
) -> None:
    if not payload.session_id or result.status != "succeeded":
        return
    assistant = output_text(result)
    if not assistant:
        return

    now = datetime.now(UTC).isoformat()
    new_messages: list[dict[str, Any]] = [
        {"role": "user", "content": input_text(payload), "runId": payload.run_id, "at": now},
        {"role": "assistant", "content": assistant, "runId": payload.run_id, "at": now},
    ]

    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT state FROM sessions WHERE id = CAST(:id AS uuid) FOR UPDATE"),
                {"id": payload.session_id},
            )
        ).first()
        if row is None:
            return
        state = dict(row[0] or {})
        messages = list(state.get("messages", []))
        messages.extend(new_messages)
        state["messages"] = messages[-MAX_TRANSCRIPT_MESSAGES:]
        await session.execute(
            text(
                "UPDATE sessions SET state = CAST(:state AS jsonb), updated_at = now() "
                "WHERE id = CAST(:id AS uuid)"
            ),
            {"state": json.dumps(state), "id": payload.session_id},
        )
        await session.commit()
