from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.store import Store
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.security.permissions import StoreRole


@dataclass(frozen=True, slots=True)
class CurrentStoreAuthorization:
    user_is_active: bool
    store_is_active: bool
    is_platform_super_admin: bool
    membership_role: StoreRole | None


class AuthorizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load_current_store_authorization(
        self, *, user_id: UUID, store_id: UUID
    ) -> CurrentStoreAuthorization:
        user_is_active = (
            await self._session.scalar(
                select(User.id).where(
                    User.id == user_id,
                    User.status == "active",
                    User.deleted_at.is_(None),
                )
            )
            is not None
        )
        store_is_active = (
            await self._session.scalar(
                select(Store.id).where(
                    Store.id == store_id,
                    Store.status == "active",
                    Store.deleted_at.is_(None),
                )
            )
            is not None
        )
        if not user_is_active or not store_is_active:
            return CurrentStoreAuthorization(user_is_active, store_is_active, False, None)

        is_platform_super_admin = (
            await self._session.scalar(
                select(PlatformRoleAssignment.id).where(
                    PlatformRoleAssignment.user_id == user_id,
                    PlatformRoleAssignment.role == "platform_super_admin",
                    PlatformRoleAssignment.revoked_at.is_(None),
                )
            )
            is not None
        )
        role_value = await self._session.scalar(
            select(StoreMembership.role).where(
                StoreMembership.store_id == store_id,
                StoreMembership.user_id == user_id,
                StoreMembership.status == "active",
                StoreMembership.revoked_at.is_(None),
            )
        )
        membership_role = StoreRole(role_value) if role_value is not None else None
        return CurrentStoreAuthorization(
            user_is_active, store_is_active, is_platform_super_admin, membership_role
        )

    async def is_active_platform_super_admin(self, *, user_id: UUID) -> bool:
        return (
            await self._session.scalar(
                select(PlatformRoleAssignment.id)
                .join(User, User.id == PlatformRoleAssignment.user_id)
                .where(
                    PlatformRoleAssignment.user_id == user_id,
                    PlatformRoleAssignment.role == "platform_super_admin",
                    PlatformRoleAssignment.revoked_at.is_(None),
                    User.status == "active",
                    User.deleted_at.is_(None),
                )
            )
            is not None
        )
