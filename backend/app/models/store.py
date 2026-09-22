from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.audit_log import AuditLog
    from app.models.store_domain import StoreDomain
    from app.models.store_membership import StoreMembership


class Store(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "stores"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'suspended')", name="status_allowed"),
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        CheckConstraint("slug = lower(btrim(slug)) AND slug <> ''", name="slug_normalized"),
        CheckConstraint("slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'", name="slug_format"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        UniqueConstraint("slug", name="uq_stores_slug"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    domains: Mapped[list["StoreDomain"]] = relationship(back_populates="store")
    memberships: Mapped[list["StoreMembership"]] = relationship(back_populates="store")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="store")
