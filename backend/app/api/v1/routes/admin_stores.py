"""Authorized store discovery for the administrator interface."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_database_session
from app.schemas.admin_stores import AuthorizedStorePage
from app.security.principal import VerifiedPrincipal, require_verified_principal
from app.services.admin_pagination import InvalidAdminCursorError
from app.services.authorization import AccessDeniedError, AuthorizationService

router = APIRouter(prefix="/admin/stores", tags=["admin-stores"])


@router.get("", response_model=AuthorizedStorePage)
async def list_authorized_stores(
    principal: Annotated[VerifiedPrincipal, Depends(require_verified_principal)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
    limit: Annotated[int, Query(ge=1, le=50)] = 24,
    search: Annotated[str | None, Query(max_length=100)] = None,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> AuthorizedStorePage:
    try:
        return await AuthorizationService(session).authorized_stores(
            principal=principal, limit=limit, search=search, cursor=cursor
        )
    except AccessDeniedError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied") from None
    except (InvalidAdminCursorError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_pagination"},
        ) from None
