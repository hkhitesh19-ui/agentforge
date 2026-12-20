import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def require_admin(
    x_admin_token: Annotated[str | None, Header(alias="X-Admin-Token")] = None,
) -> None:
    settings = get_settings()
    if not settings.admin_token:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ADMIN_TOKEN_NOT_CONFIGURED",
                "message": "Set ADMIN_TOKEN to enable API key management",
            },
        )
    if not x_admin_token or not secrets.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(
            status_code=401,
            detail={"code": "ADMIN_UNAUTHORIZED", "message": "Admin token required"},
        )


AdminDep = Annotated[None, Depends(require_admin)]
