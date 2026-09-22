from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.store import Store


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "authorization_scope IN ('platform', 'store', 'system')",
            name="authorization_scope_allowed",
        ),
        CheckConstraint(
            "authorization_scope <> 'store' OR store_id IS NOT NULL",
            name="store_scope_requires_store",
        ),
        CheckConstraint(
            "authorization_scope = 'system' OR actor_user_id IS NOT NULL",
            name="user_scope_requires_actor",
        ),
        CheckConstraint("action = btrim(action) AND action <> ''", name="action_nonempty"),
        CheckConstraint(
            "subject_type = btrim(subject_type) AND subject_type <> ''",
            name="subject_type_nonempty",
        ),
        Index("ix_audit_logs_store_id_occurred_at", "store_id", "occurred_at"),
        Index("ix_audit_logs_actor_user_id", "actor_user_id"),
        Index("ix_audit_logs_subject", "subject_type", "subject_id"),
    )

    store_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("stores.id", name="fk_audit_logs_store_id_stores", ondelete="RESTRICT")
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", name="fk_audit_logs_actor_user_id_users", ondelete="RESTRICT")
    )
    authorization_scope: Mapped[str] = mapped_column(String(20), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(100), nullable=False)
    subject_id: Mapped[UUID | None] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )

    store: Mapped["Store | None"] = relationship(back_populates="audit_logs")
