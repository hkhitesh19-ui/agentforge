"""Session persistence: create, list and resume short-term conversations."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import SessionDep
from app.api.models import (
    SessionCreateRequest,
    SessionDetail,
    SessionMessage,
    SessionSummary,
)
from app.models.session import AgentSession

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


def _messages(state: dict[str, Any] | None) -> list[SessionMessage]:
    raw = (state or {}).get("messages", [])
    messages: list[SessionMessage] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str):
            messages.append(
                SessionMessage(
                    role=role,
                    content=content,
                    run_id=item.get("runId"),
                    at=item.get("at"),
                )
            )
    return messages


def _summary(record: AgentSession) -> SessionSummary:
    return SessionSummary(
        id=str(record.id),
        title=record.title,
        message_count=len(_messages(record.state)),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post("", response_model=SessionDetail, status_code=201)
async def create_session(
    request: SessionCreateRequest,
    session: SessionDep,
) -> SessionDetail:
    record = AgentSession(title=request.title, state={"messages": []})
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return SessionDetail(
        **_summary(record).model_dump(),
        messages=[],
    )


@router.get("", response_model=list[SessionSummary])
async def list_sessions(session: SessionDep) -> list[SessionSummary]:
    rows = (
        await session.execute(
            select(AgentSession).order_by(AgentSession.updated_at.desc()).limit(50)
        )
    ).scalars()
    return [_summary(record) for record in rows]


@router.get("/{session_id}", response_model=SessionDetail)
async def get_session_detail(
    session_id: str,
    session: SessionDep,
) -> SessionDetail:
    try:
        identifier = uuid.UUID(session_id)
    except ValueError as exc:
        raise _not_found() from exc

    record = await session.get(AgentSession, identifier)
    if record is None:
        raise _not_found()

    return SessionDetail(**_summary(record).model_dump(), messages=_messages(record.state))


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "SESSION_NOT_FOUND", "message": "Session not found"},
    )


@router.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str, session: SessionDep) -> None:
    try:
        identifier = uuid.UUID(session_id)
    except ValueError as exc:
        raise _not_found() from exc
    record = await session.get(AgentSession, identifier)
    if record is None:
        raise _not_found()
    await session.delete(record)
    await session.commit()
