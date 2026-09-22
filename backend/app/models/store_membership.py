from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.store import Store
    from app.models.user import User

STORE_ROLES = (
    "store_owner",
    "store_admin",
    "product_manager",
    "order_manager",
    "inventory_manager",
    "viewer",
)


class StoreMembership(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "store_memberships"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="status_allowed"),
        CheckConstraint(
            "role IN ('store_owner', 'store_admin', 'product_manager', 'order_manager', "
            "'inventory_manager', 'viewer')",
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
        CheckConstraint(
            "(status = 'revoked') = (revoked_at IS NOT NULL)",
            name="status_matches_revocation",
        ),
        CheckConstraint(
            "revoked_at IS NOT NULL OR revoked_by_user_id IS NULL",
            name="current_membership_has_no_revocation_actor",
        ),
        Index("ix_store_memberships_store_id", "store_id"),
        Index("ix_store_memberships_user_id", "user_id"),
        Index(
            "uq_store_memberships_one_current_per_user_store",
            "store_id",
            "user_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index(
            "uq_store_memberships_one_current_owner_per_store",
            "store_id",
            unique=True,
            postgresql_where=text("role = 'store_owner' AND revoked_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        ForeignKey("stores.id", name="fk_store_memberships_store_id_stores", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_store_memberships_user_id_users", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    assigned_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_store_memberships_assigned_by_user_id_users",
            ondelete="RESTRICT",
        )
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_store_memberships_revoked_by_user_id_users",
            ondelete="RESTRICT",
        )
    )

    store: Mapped["Store"] = relationship(back_populates="memberships")
    user: Mapped["User"] = relationship(back_populates="memberships", foreign_keys=[user_id])
