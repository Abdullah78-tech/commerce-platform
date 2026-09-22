from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_database_session
from app.security.context import PlatformAccessContext, StoreAccessContext
from app.security.permissions import Permission
from app.security.principal import VerifiedPrincipal, require_verified_principal
from app.services.authorization import AccessDeniedError, AuthorizationService

StoreAuthorizationDependency = Callable[..., Awaitable[StoreAccessContext]]


def require_store_permission(permission: Permission) -> StoreAuthorizationDependency:
    async def dependency(
        store_id: UUID,
        principal: Annotated[VerifiedPrincipal, Depends(require_verified_principal)],
        session: Annotated[AsyncSession, Depends(get_database_session)],
    ) -> StoreAccessContext:
        try:
            return await AuthorizationService(session).authorize_store_access(
                principal=principal,
                store_id=store_id,
                permission=permission,
            )
        except AccessDeniedError:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Store access denied",
            ) from None

    return dependency


async def require_platform_access(
    principal: Annotated[VerifiedPrincipal, Depends(require_verified_principal)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> PlatformAccessContext:
    try:
        return await AuthorizationService(session).authorize_platform_access(principal=principal)
    except AccessDeniedError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform access denied",
        ) from None
