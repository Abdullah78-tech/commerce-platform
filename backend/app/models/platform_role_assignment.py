from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class PlatformRoleAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "platform_role_assignments"
    __table_args__ = (
        CheckConstraint(
            "role = 'platform_super_admin'",
            name="role_allowed",
        ),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= assigned_at",
            name="revoked_at_not_before_assigned_at",
        ),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_by_user_id IS NOT NULL",
            name="revocation_actor_required",
        ),
        Index("ix_platform_role_assignments_user_id", "user_id"),
        Index(
            "uq_platform_role_assignments_one_current_super_admin",
            "role",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_platform_role_assignments_user_id_users", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    assigned_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_platform_role_assignments_assigned_by_user_id_users",
            ondelete="RESTRICT",
        )
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_platform_role_assignments_revoked_by_user_id_users",
            ondelete="RESTRICT",
        )
    )

    user: Mapped["User"] = relationship(
        back_populates="platform_role_assignments", foreign_keys=[user_id]
    )
