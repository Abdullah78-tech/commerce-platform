from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.store_membership import StoreMembership
from app.repositories.store_membership import StoreMembershipRepository
from app.security.context import StoreAccessContext
from app.security.permissions import Permission, StoreRole
from app.services.audit import AuditService


class MembershipChangeError(Exception):
    pass


class StoreMembershipService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = StoreMembershipRepository(session)
        self._audit = AuditService(session)

    async def assign_membership(
        self,
        *,
        context: StoreAccessContext,
        user_id: UUID,
        role: StoreRole,
    ) -> StoreMembership:
        context.require(Permission.MEMBERSHIP_MANAGE)
        self._reject_generic_ownership(role)
        if not await self._repository.active_user_exists(user_id=user_id):
            raise MembershipChangeError("Target user is not active")
        if await self._repository.get_current(context=context, user_id=user_id) is not None:
            raise MembershipChangeError("A current membership already exists")
        membership = self._repository.add(context=context, user_id=user_id, role=role.value)
        await self._session.flush()
        self._audit.record_store_event(
            context=context,
            action="store_membership.assigned",
            subject_type="store_membership",
            subject_id=membership.id,
        )
        return membership

    async def change_role(
        self,
        *,
        context: StoreAccessContext,
        user_id: UUID,
        role: StoreRole,
    ) -> StoreMembership:
        context.require(Permission.MEMBERSHIP_MANAGE)
        self._reject_generic_ownership(role)
        membership = await self._repository.get_current(
            context=context, user_id=user_id, for_update=True
        )
        if membership is None:
            raise MembershipChangeError("Current membership not found")
        if membership.role == StoreRole.STORE_OWNER.value:
            raise MembershipChangeError("Ownership transfer requires the dedicated operation")
        membership.role = role.value
        self._audit.record_store_event(
            context=context,
            action="store_membership.role_changed",
            subject_type="store_membership",
            subject_id=membership.id,
        )
        return membership

    async def transfer_ownership(
        self,
        *,
        context: StoreAccessContext,
        new_owner_user_id: UUID,
    ) -> None:
        context.require(Permission.OWNERSHIP_TRANSFER)
        if not await self._repository.lock_active_store(context=context):
            raise MembershipChangeError("The store is not active")
        owner = await self._repository.get_current_owner(context=context, for_update=True)
        if owner is None:
            raise MembershipChangeError("The store has no current owner")
        if not context.is_platform_super_admin and owner.user_id != context.principal_user_id:
            raise MembershipChangeError("The caller is no longer the current owner")
        new_owner = await self._repository.get_current(
            context=context, user_id=new_owner_user_id, for_update=True
        )
        if (
            new_owner is None
            or new_owner.status != "active"
            or not await self._repository.active_user_exists(user_id=new_owner_user_id)
        ):
            raise MembershipChangeError("An active successor user and membership are required")
        if owner.id == new_owner.id:
            raise MembershipChangeError("The user already owns this store")
        owner.role = StoreRole.STORE_ADMIN.value
        await self._session.flush()
        new_owner.role = StoreRole.STORE_OWNER.value
        await self._session.flush()
        self._audit.record_store_event(
            context=context,
            action="store_membership.ownership_transferred",
            subject_type="store_membership",
            subject_id=new_owner.id,
        )

    @staticmethod
    def _reject_generic_ownership(role: StoreRole) -> None:
        if role is StoreRole.STORE_OWNER:
            raise MembershipChangeError("Ownership transfer requires the dedicated operation")
