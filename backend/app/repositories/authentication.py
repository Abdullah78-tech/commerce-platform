from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.admin_credential import AdminCredential
from app.models.admin_login_throttle import AdminLoginThrottle
from app.models.admin_session import AdminSession
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.user import User


class AuthenticationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_login_identifier(self, identifier_hash: str) -> None:
        key = int(identifier_hash[:16], 16)
        if key >= 2**63:
            key -= 2**64
        await self._session.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})

    async def get_throttle(self, identifier_hash: str) -> AdminLoginThrottle | None:
        return await self._session.get(AdminLoginThrottle, identifier_hash, with_for_update=True)

    async def get_login_account(self, normalized_email: str) -> tuple[User, AdminCredential] | None:
        row = (
            await self._session.execute(
                select(User, AdminCredential)
                .join(AdminCredential, AdminCredential.user_id == User.id)
                .where(sa.func.lower(User.email) == normalized_email)
            )
        ).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_session(self, token_hash: str) -> AdminSession | None:
        return await self._session.scalar(
            select(AdminSession).where(AdminSession.token_hash == token_hash).with_for_update()
        )

    async def get_user(self, user_id: UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def has_any_super_admin_assignment(self) -> bool:
        return (
            await self._session.scalar(
                select(PlatformRoleAssignment.id).where(
                    PlatformRoleAssignment.role == "platform_super_admin",
                )
            )
            is not None
        )
