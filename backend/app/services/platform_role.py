from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform_role_assignment import PlatformRoleAssignment
from app.security.context import PlatformAccessContext
from app.services.audit import AuditService


class PlatformRoleService:
    """Platform roles are deliberately outside the store authorization boundary."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    async def assign_super_admin(
        self, *, context: PlatformAccessContext, user_id: UUID
    ) -> PlatformRoleAssignment:
        if not isinstance(context, PlatformAccessContext):
            raise PermissionError("Platform authorization is required")
        assignment = PlatformRoleAssignment(
            user_id=user_id,
            role="platform_super_admin",
            assigned_by_user_id=context.principal_user_id,
        )
        self._session.add(assignment)
        await self._session.flush()
        self._audit.record_platform_event(
            context=context,
            action="platform_role.assigned",
            subject_type="platform_role_assignment",
            subject_id=assignment.id,
        )
        return assignment
