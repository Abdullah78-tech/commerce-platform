from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ProductVariant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "sku IS NULL OR (sku = upper(btrim(sku)) AND sku ~ '^[A-Z0-9][A-Z0-9._/-]*$')",
            name="sku_normalized",
        ),
        CheckConstraint("(barcode IS NULL) = (barcode_type IS NULL)", name="barcode_fields_match"),
        CheckConstraint(
            "barcode_type IS NULL OR barcode_type IN ('gtin', 'custom')",
            name="barcode_type_allowed",
        ),
        CheckConstraint(
            "barcode IS NULL OR (barcode = btrim(barcode) AND barcode <> '')",
            name="barcode_normalized",
        ),
        CheckConstraint(
            "barcode_type <> 'gtin' OR (barcode ~ '^[0-9]+$' "
            "AND length(barcode) IN (8, 12, 13, 14))",
            name="gtin_shape",
        ),
        CheckConstraint(
            "barcode_type <> 'custom' OR barcode ~ '^[A-Z0-9][A-Z0-9._/-]*$'",
            name="custom_barcode_shape",
        ),
        CheckConstraint("minimum_quantity > 0 AND quantity_step > 0", name="quantities_positive"),
        CheckConstraint("quantity_scale BETWEEN 0 AND 6", name="quantity_scale_allowed"),
        CheckConstraint(
            "selling_unit_code NOT IN ('item', 'set') OR quantity_scale = 0",
            name="count_scale_zero",
        ),
        CheckConstraint(
            "minimum_quantity = round(minimum_quantity, quantity_scale) "
            "AND quantity_step = round(quantity_step, quantity_scale)",
            name="quantities_fit_scale",
        ),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_variants_store_product_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["selling_unit_code"],
            ["selling_units.code"],
            name="fk_product_variants_selling_unit",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "store_id", "product_id", "id", name="uq_product_variants_store_product_id"
        ),
        Index(
            "uq_product_variants_current_combination",
            "store_id",
            "product_id",
            "combination_key",
            unique=True,
            postgresql_where=text("status IN ('draft', 'active') AND deleted_at IS NULL"),
        ),
        Index(
            "uq_product_variants_store_sku",
            "store_id",
            "sku",
            unique=True,
            postgresql_where=text("sku IS NOT NULL"),
        ),
        Index(
            "uq_product_variants_store_barcode",
            "store_id",
            "barcode",
            unique=True,
            postgresql_where=text("barcode IS NOT NULL"),
        ),
        Index("ix_product_variants_store_status_id", "store_id", "status", "id"),
        Index("ix_product_variants_product_status_id", "store_id", "product_id", "status", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    combination_key: Mapped[str] = mapped_column(Text, nullable=False)
    sku: Mapped[str | None] = mapped_column(String(64))
    barcode: Mapped[str | None] = mapped_column(String(64))
    barcode_type: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'draft'"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    selling_unit_code: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'item'")
    )
    minimum_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, server_default=text("1")
    )
    quantity_step: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), nullable=False, server_default=text("1")
    )
    quantity_scale: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
