"""API key management. Disabled unless ADMIN_TOKEN is configured.

There is no user auth yet, so key creation is protected by an operator token
instead of being open to anyone who can reach the API.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import AdminDep, SessionDep
from app.api.models import ApiKeyCreated, ApiKeyCreateRequest, ApiKeySummary
from app.models.version import ApiKey
from app.services.api_keys import generate_key

router = APIRouter(prefix="/api/v1/api-keys", tags=["api-keys"])


@router.post("", response_model=ApiKeyCreated, status_code=201)
async def create_key(
    request: ApiKeyCreateRequest, session: SessionDep, _: AdminDep
) -> ApiKeyCreated:
    key, prefix, digest = generate_key()
    record = ApiKey(name=request.name, prefix=prefix, key_hash=digest)
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return ApiKeyCreated(
        id=str(record.id),
        name=record.name,
        prefix=record.prefix,
        key=key,
        created_at=record.created_at,
    )


@router.get("", response_model=list[ApiKeySummary])
async def list_keys(session: SessionDep, _: AdminDep) -> list[ApiKeySummary]:
    rows = (
        await session.execute(select(ApiKey).order_by(ApiKey.created_at.desc()).limit(100))
    ).scalars()
    return [
        ApiKeySummary(
            id=str(record.id),
            name=record.name,
            prefix=record.prefix,
            created_at=record.created_at,
            revoked_at=record.revoked_at,
            last_used_at=record.last_used_at,
        )
        for record in rows
    ]


@router.delete("/{key_id}", status_code=204)
async def revoke_key(key_id: str, session: SessionDep, _: AdminDep) -> None:
    try:
        identifier = uuid.UUID(key_id)
    except ValueError as exc:
        raise _not_found() from exc
    record = await session.get(ApiKey, identifier)
    if record is None:
        raise _not_found()
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        await session.commit()


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "API_KEY_NOT_FOUND", "message": "API key not found"},
    )
