from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Product(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        CheckConstraint("slug = lower(btrim(slug)) AND slug <> ''", name="slug_normalized"),
        CheckConstraint("slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'", name="slug_format"),
        CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        CheckConstraint("status <> 'draft' OR published_at IS NULL", name="draft_is_unpublished"),
        CheckConstraint(
            "status <> 'active' OR (published_at IS NOT NULL AND archived_at IS NULL)",
            name="active_is_published",
        ),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name="status_matches_archived_at",
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        CheckConstraint(
            "published_at IS NULL OR published_at >= created_at",
            name="published_at_not_before_created_at",
        ),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        UniqueConstraint("store_id", "id", name="uq_products_store_id_id"),
        UniqueConstraint("store_id", "slug", name="uq_products_store_id_slug"),
        Index("ix_products_store_status_id", "store_id", "status", "id"),
        Index("ix_products_store_name_id", "store_id", "name", "id"),
        Index("ix_products_search_vector", "search_vector", postgresql_using="gin"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_products_store_id_stores", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    short_description: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple'::regconfig, "
            "coalesce(name, '') || ' ' || coalesce(short_description, ''))",
            persisted=True,
        ),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'draft'"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
