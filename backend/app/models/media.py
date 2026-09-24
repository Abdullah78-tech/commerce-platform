"""Store-owned media assets and historical gallery assignments."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class MediaAsset(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        CheckConstraint(
            "status IN ('processing', 'ready', 'failed', 'archived')", name="status_allowed"
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("storage_provider IN ('local', 'object')", name="storage_provider_allowed"),
        CheckConstraint(
            "storage_key ~ '^[a-f0-9]{32}/[a-f0-9]{32}\\.(jpg|png|webp)$'",
            name="storage_key_opaque",
        ),
        CheckConstraint(
            "mime_type IS NULL OR mime_type IN ('image/jpeg','image/png','image/webp')",
            name="mime_type_allowed",
        ),
        CheckConstraint(
            "checksum_sha256 IS NULL OR checksum_sha256 ~ '^[a-f0-9]{64}$'",
            name="checksum_format",
        ),
        CheckConstraint(
            "byte_size IS NULL OR byte_size BETWEEN 1 AND 5242880", name="byte_size_bounded"
        ),
        CheckConstraint(
            "(width IS NULL AND height IS NULL) OR "
            "(width BETWEEN 1 AND 4096 AND height BETWEEN 1 AND 4096 "
            "AND width::bigint * height::bigint <= 16000000)",
            name="dimensions_bounded",
        ),
        CheckConstraint(
            "failure_code IS NULL OR failure_code IN "
            "('invalid_image','unsupported_format','too_large','processing_timeout',"
            "'storage_failure')",
            name="failure_code_allowed",
        ),
        CheckConstraint(
            "(status = 'ready' AND ready_at IS NOT NULL AND failed_at IS NULL "
            "AND archived_at IS NULL AND failure_code IS NULL "
            "AND checksum_sha256 IS NOT NULL AND mime_type IS NOT NULL "
            "AND byte_size IS NOT NULL AND width IS NOT NULL AND height IS NOT NULL) "
            "OR (status = 'processing' AND ready_at IS NULL AND failed_at IS NULL "
            "AND archived_at IS NULL AND failure_code IS NULL) "
            "OR (status = 'failed' AND failed_at IS NOT NULL AND ready_at IS NULL "
            "AND archived_at IS NULL AND failure_code IS NOT NULL) "
            "OR (status = 'archived' AND archived_at IS NOT NULL)",
            name="lifecycle_valid",
        ),
        CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        CheckConstraint("ready_at IS NULL OR ready_at >= created_at", name="ready_after_created"),
        CheckConstraint(
            "failed_at IS NULL OR failed_at >= created_at", name="failed_after_created"
        ),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at", name="archived_after_created"
        ),
        UniqueConstraint("store_id", "id", name="uq_media_assets_store_id_id"),
        UniqueConstraint("storage_provider", "storage_key", name="uq_media_assets_storage_key"),
        Index("ix_media_assets_store_status_id", "store_id", "status", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_media_assets_store", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_media_assets_creator", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'processing'")
    )
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    storage_provider: Mapped[str] = mapped_column(String(20), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64))
    mime_type: Mapped[str | None] = mapped_column(String(32))
    byte_size: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None] = mapped_column(BigInteger)
    height: Mapped[int | None] = mapped_column(BigInteger)
    failure_code: Mapped[str | None] = mapped_column(String(32))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductMediaAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "product_media_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_media_store_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "asset_id"],
            ["media_assets.store_id", "media_assets.id"],
            name="fk_product_media_store_asset",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint("alt_text = btrim(alt_text) AND alt_text <> ''", name="alt_text_valid"),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at", name="removal_after_assignment"
        ),
        Index(
            "uq_product_media_current_asset",
            "store_id",
            "product_id",
            "asset_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "uq_product_media_current_position",
            "store_id",
            "product_id",
            "sort_position",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "uq_product_media_current_primary",
            "store_id",
            "product_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL AND is_primary"),
        ),
        Index(
            "ix_product_media_current_order",
            "store_id",
            "product_id",
            "sort_position",
            "id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False)
    alt_text: Mapped[str] = mapped_column(String(300), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VariantMediaAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "variant_media_assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_variant_media_store_product_variant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "asset_id"],
            ["media_assets.store_id", "media_assets.id"],
            name="fk_variant_media_store_asset",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint("alt_text = btrim(alt_text) AND alt_text <> ''", name="alt_text_valid"),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at", name="removal_after_assignment"
        ),
        Index(
            "uq_variant_media_current_asset",
            "store_id",
            "product_id",
            "variant_id",
            "asset_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "uq_variant_media_current_position",
            "store_id",
            "product_id",
            "variant_id",
            "sort_position",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_variant_media_current_order",
            "store_id",
            "product_id",
            "variant_id",
            "sort_position",
            "id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False)
    alt_text: Mapped[str] = mapped_column(String(300), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
