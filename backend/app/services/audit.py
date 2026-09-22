from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.security.context import PlatformAccessContext, StoreAccessContext


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def record_store_event(
        self,
        *,
        context: StoreAccessContext,
        action: str,
        subject_type: str,
        subject_id: UUID | None,
    ) -> None:
        self._session.add(
            AuditLog(
                authorization_scope=context.authorization_scope,
                store_id=context.store_id,
                actor_user_id=context.principal_user_id,
                action=action,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        )

    def record_platform_event(
        self,
        *,
        context: PlatformAccessContext,
        action: str,
        subject_type: str,
        subject_id: UUID | None,
    ) -> None:
        self._session.add(
            AuditLog(
                authorization_scope="platform",
                store_id=None,
                actor_user_id=context.principal_user_id,
                action=action,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        )
