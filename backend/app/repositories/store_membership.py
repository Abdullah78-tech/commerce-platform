from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.store import Store
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.security.context import StoreAccessContext


class StoreMembershipRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_active_store(self, *, context: StoreAccessContext) -> bool:
        return (
            await self._session.scalar(
                select(Store.id)
                .where(
                    Store.id == context.store_id,
                    Store.status == "active",
                    Store.deleted_at.is_(None),
                )
                .with_for_update()
            )
            is not None
        )

    async def get_current(
        self,
        *,
        context: StoreAccessContext,
        user_id: UUID,
        for_update: bool = False,
    ) -> StoreMembership | None:
        statement = select(StoreMembership).where(
            StoreMembership.store_id == context.store_id,
            StoreMembership.user_id == user_id,
            StoreMembership.revoked_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_current_owner(
        self, *, context: StoreAccessContext, for_update: bool = False
    ) -> StoreMembership | None:
        statement = select(StoreMembership).where(
            StoreMembership.store_id == context.store_id,
            StoreMembership.role == "store_owner",
            StoreMembership.revoked_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def active_user_exists(self, *, user_id: UUID) -> bool:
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

    def add(self, *, context: StoreAccessContext, user_id: UUID, role: str) -> StoreMembership:
        membership = StoreMembership(
            store_id=context.store_id,
            user_id=user_id,
            role=role,
            status="active",
            assigned_by_user_id=context.principal_user_id,
        )
        self._session.add(membership)
        return membership
