from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.authorization import AuthorizationRepository
from app.security.context import PlatformAccessContext, StoreAccessContext
from app.security.permissions import Permission, permissions_for_role
from app.security.principal import VerifiedPrincipal
from app.services.audit import AuditService


class AccessDeniedError(Exception):
    pass


class AuthorizationService:
    def __init__(self, session: AsyncSession) -> None:
        self._repository = AuthorizationRepository(session)
        self._audit = AuditService(session)

    async def authorize_store_access(
        self,
        *,
        principal: VerifiedPrincipal,
        store_id: UUID,
        permission: Permission,
    ) -> StoreAccessContext:
        current = await self._repository.load_current_store_authorization(
            user_id=principal.user_id, store_id=store_id
        )
        if not current.user_is_active or not current.store_is_active:
            raise AccessDeniedError

        if current.is_platform_super_admin:
            context = StoreAccessContext(
                store_id=store_id,
                principal_user_id=principal.user_id,
                role=None,
                permissions=frozenset(Permission),
                authorization_scope="platform",
            )
            self._audit.record_store_event(
                context=context,
                action="authorization.platform_store_access",
                subject_type="store",
                subject_id=store_id,
            )
            return context

        if current.membership_role is None:
            raise AccessDeniedError
        permissions = permissions_for_role(current.membership_role)
        if permission not in permissions:
            raise AccessDeniedError
        return StoreAccessContext(
            store_id=store_id,
            principal_user_id=principal.user_id,
            role=current.membership_role,
            permissions=permissions,
            authorization_scope="store",
        )

    async def authorize_platform_access(
        self, *, principal: VerifiedPrincipal
    ) -> PlatformAccessContext:
        if not await self._repository.is_active_platform_super_admin(user_id=principal.user_id):
            raise AccessDeniedError
        return PlatformAccessContext(principal_user_id=principal.user_id)
