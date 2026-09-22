from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.store import Store


class StoreDomain(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "store_domains"
    __table_args__ = (
        CheckConstraint(
            "hostname = lower(btrim(hostname)) AND hostname <> ''",
            name="hostname_normalized",
        ),
        CheckConstraint(
            "hostname ~ '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+"
            "[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$'",
            name="hostname_format",
        ),
        CheckConstraint(
            "updated_at >= created_at",
            name="updated_at_not_before_created_at",
        ),
        CheckConstraint(
            "verified_at IS NULL OR verified_at >= created_at",
            name="verified_at_not_before_created_at",
        ),
        CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        UniqueConstraint("hostname", name="uq_store_domains_hostname"),
        Index("ix_store_domains_store_id", "store_id"),
        Index(
            "uq_store_domains_one_current_primary_per_store",
            "store_id",
            unique=True,
            postgresql_where=text("is_primary AND deleted_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        ForeignKey("stores.id", name="fk_store_domains_store_id_stores", ondelete="RESTRICT"),
        nullable=False,
    )
    hostname: Mapped[str] = mapped_column(String(253), nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    store: Mapped["Store"] = relationship(back_populates="domains")
