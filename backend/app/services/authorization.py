from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.authorization import AuthorizationRepository
from app.schemas.admin_stores import AuthorizedStorePage, AuthorizedStoreSummary
from app.security.context import PlatformAccessContext, StoreAccessContext
from app.security.permissions import Permission, permissions_for_role
from app.security.principal import VerifiedPrincipal
from app.services.admin_pagination import decode_admin_cursor, encode_admin_cursor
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

    async def authorized_stores(
        self,
        *,
        principal: VerifiedPrincipal,
        limit: int,
        search: str | None,
        cursor: str | None,
    ) -> AuthorizedStorePage:
        normalized_search = "" if search is None else search.strip()
        if search is not None and normalized_search != search:
            raise ValueError("invalid search")
        if any(ord(character) < 32 or ord(character) == 127 for character in normalized_search):
            raise ValueError("invalid search")
        platform = await self._repository.is_active_platform_super_admin(user_id=principal.user_id)
        scope = f"authorized-stores:{principal.user_id}:{'platform' if platform else 'store'}"
        after = decode_admin_cursor(cursor, scope=scope, search=normalized_search.casefold())
        records = await self._repository.list_authorized_stores(
            user_id=principal.user_id,
            platform=platform,
            limit=limit,
            search=normalized_search,
            after=after,
        )
        if not await self._repository.is_active_user(user_id=principal.user_id):
            raise AccessDeniedError
        next_cursor = None
        if records.has_more and records.items:
            last = records.items[-1].store
            next_cursor = encode_admin_cursor(
                scope=scope,
                search=normalized_search.casefold(),
                order=last.name,
                identifier=last.id,
            )
        return AuthorizedStorePage(
            items=[
                AuthorizedStoreSummary(
                    id=item.store.id,
                    name=item.store.name,
                    slug=item.store.slug,
                    authorization_scope=records.authorization_scope,
                    role=item.role,
                )
                for item in records.items
            ],
            next_cursor=next_cursor,
        )
