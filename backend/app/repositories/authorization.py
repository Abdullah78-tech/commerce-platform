from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Select, and_, literal, or_, select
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


@dataclass(frozen=True, slots=True)
class AuthorizedStoreRecord:
    store: Store
    role: StoreRole | None


@dataclass(frozen=True, slots=True)
class AuthorizedStoreRecords:
    items: list[AuthorizedStoreRecord]
    has_more: bool
    authorization_scope: Literal["platform", "store"]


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

    async def is_active_user(self, *, user_id: UUID) -> bool:
        return (
            await self._session.scalar(
                select(User.id).where(
                    User.id == user_id,
                    User.status == "active",
                    User.deleted_at.is_(None),
                )
            )
            is not None
        )

    async def list_authorized_stores(
        self,
        *,
        user_id: UUID,
        platform: bool,
        limit: int,
        search: str,
        after: tuple[str, UUID] | None,
    ) -> AuthorizedStoreRecords:
        base_conditions = [Store.status == "active", Store.deleted_at.is_(None)]
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            base_conditions.append(
                or_(Store.name.ilike(pattern, escape="\\"), Store.slug.ilike(pattern, escape="\\"))
            )
        if after is not None:
            order, identifier = after
            base_conditions.append(
                or_(Store.name > order, and_(Store.name == order, Store.id > identifier))
            )

        statement: Select[Any]
        if platform:
            statement = select(Store, literal(None))
        else:
            statement = (
                select(Store, StoreMembership.role)
                .join(StoreMembership, StoreMembership.store_id == Store.id)
                .join(User, User.id == StoreMembership.user_id)
                .where(
                    StoreMembership.user_id == user_id,
                    StoreMembership.status == "active",
                    StoreMembership.revoked_at.is_(None),
                    User.status == "active",
                    User.deleted_at.is_(None),
                )
            )
        rows = (
            await self._session.execute(
                statement.where(*base_conditions).order_by(Store.name, Store.id).limit(limit + 1)
            )
        ).all()
        return AuthorizedStoreRecords(
            items=[
                AuthorizedStoreRecord(store=store, role=StoreRole(role) if role else None)
                for store, role in rows[:limit]
            ],
            has_more=len(rows) > limit,
            authorization_scope="platform" if platform else "store",
        )
