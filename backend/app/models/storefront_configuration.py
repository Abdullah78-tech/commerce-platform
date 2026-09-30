"""Immutable storefront configuration revisions and store-scoped references."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin


class StorefrontConfigurationRevision(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "storefront_configuration_revisions"
    __table_args__ = (
        CheckConstraint("revision_number > 0", name="revision_number_positive"),
        CheckConstraint("jsonb_typeof(branding) = 'object'", name="branding_object"),
        CheckConstraint("jsonb_typeof(theme) = 'object'", name="theme_object"),
        CheckConstraint("jsonb_typeof(navigation) = 'object'", name="navigation_object"),
        CheckConstraint("jsonb_typeof(homepage) = 'array'", name="homepage_array"),
        CheckConstraint("octet_length(branding::text) <= 32768", name="branding_size_bounded"),
        CheckConstraint("octet_length(theme::text) <= 16384", name="theme_size_bounded"),
        CheckConstraint("octet_length(navigation::text) <= 65536", name="navigation_size_bounded"),
        CheckConstraint("octet_length(homepage::text) <= 131072", name="homepage_size_bounded"),
        UniqueConstraint("store_id", "id", name="uq_storefront_revisions_store_id_id"),
        UniqueConstraint(
            "store_id",
            "revision_number",
            name="uq_storefront_revisions_store_revision_number",
        ),
        Index(
            "ix_storefront_revisions_store_created",
            "store_id",
            "created_at",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_storefront_revisions_store", ondelete="RESTRICT"),
        nullable=False,
    )
    revision_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    branding: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    theme: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    navigation: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    homepage: Mapped[list[object]] = mapped_column(JSONB, nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_storefront_revisions_created_by", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


class StorefrontConfiguration(Base):
    __tablename__ = "storefront_configurations"
    __table_args__ = (
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        CheckConstraint(
            "(published_revision_id IS NULL) = (published_at IS NULL)",
            name="published_timestamp_matches",
        ),
        CheckConstraint(
            "(published_revision_id IS NULL) = (published_by_user_id IS NULL)",
            name="published_actor_matches",
        ),
        ForeignKeyConstraint(
            ["store_id", "draft_revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_config_draft_revision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "published_revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_config_published_revision",
            ondelete="RESTRICT",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_storefront_config_store", ondelete="RESTRICT"),
        primary_key=True,
    )
    draft_revision_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    published_revision_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_by_user_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_storefront_config_published_by", ondelete="RESTRICT"),
    )


class StorefrontRevisionReference(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "storefront_revision_references"
    __table_args__ = (
        CheckConstraint(
            "target_type IN ('media', 'product', 'category', 'collection')",
            name="target_type_allowed",
        ),
        CheckConstraint(
            "reference_path = btrim(reference_path) AND reference_path <> '' "
            "AND length(reference_path) <= 200",
            name="reference_path_valid",
        ),
        CheckConstraint(
            "(target_type = 'media' AND media_asset_id IS NOT NULL AND product_id IS NULL "
            "AND category_id IS NULL AND collection_id IS NULL) OR "
            "(target_type = 'product' AND media_asset_id IS NULL AND product_id IS NOT NULL "
            "AND category_id IS NULL AND collection_id IS NULL) OR "
            "(target_type = 'category' AND media_asset_id IS NULL AND product_id IS NULL "
            "AND category_id IS NOT NULL AND collection_id IS NULL) OR "
            "(target_type = 'collection' AND media_asset_id IS NULL AND product_id IS NULL "
            "AND category_id IS NULL AND collection_id IS NOT NULL)",
            name="target_shape_valid",
        ),
        ForeignKeyConstraint(
            ["store_id", "revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_references_store_revision",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "media_asset_id"],
            ["media_assets.store_id", "media_assets.id"],
            name="fk_storefront_references_store_media",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_storefront_references_store_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "category_id"],
            ["categories.store_id", "categories.id"],
            name="fk_storefront_references_store_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "collection_id"],
            ["collections.store_id", "collections.id"],
            name="fk_storefront_references_store_collection",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "store_id",
            "revision_id",
            "reference_path",
            name="uq_storefront_references_revision_path",
        ),
        Index(
            "ix_storefront_references_revision",
            "store_id",
            "revision_id",
            "target_type",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_storefront_references_store", ondelete="RESTRICT"),
        nullable=False,
    )
    revision_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    reference_path: Mapped[str] = mapped_column(String(200), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    media_asset_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    product_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    category_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    collection_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
