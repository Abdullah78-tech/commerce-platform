"""Store-owned locations, exact inventory levels, and append-only stock history."""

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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class InventoryLocation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_locations"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'", name="code_normalized"),
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_valid"),
        CheckConstraint("status IN ('active', 'archived')", name="status_allowed"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="archive_timestamp_matches"
        ),
        CheckConstraint("fulfillment_priority BETWEEN 0 AND 10000", name="priority_bounded"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at", name="archived_after_created"
        ),
        UniqueConstraint("store_id", "id", name="uq_inventory_locations_store_id"),
        UniqueConstraint("store_id", "code", name="uq_inventory_locations_store_code"),
        Index(
            "ix_inventory_locations_store_status_priority",
            "store_id",
            "status",
            "fulfillment_priority",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_inventory_locations_store", ondelete="RESTRICT"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    fulfillment_priority: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InventoryLevel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_levels"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "location_id"],
            ["inventory_locations.store_id", "inventory_locations.id"],
            name="fk_inventory_levels_store_location",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_inventory_levels_store_product_variant",
            ondelete="RESTRICT",
        ),
        CheckConstraint("reserved_quantity >= 0", name="reserved_nonnegative"),
        CheckConstraint(
            "on_hand_quantity >= 0 OR allow_backorder", name="negative_requires_backorder"
        ),
        CheckConstraint(
            "reserved_quantity <= greatest(on_hand_quantity, 0) OR allow_backorder",
            name="reserved_bounded",
        ),
        CheckConstraint("safety_stock_quantity >= 0", name="safety_nonnegative"),
        CheckConstraint("low_stock_threshold >= 0", name="threshold_nonnegative"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        UniqueConstraint("store_id", "id", name="uq_inventory_levels_store_id"),
        UniqueConstraint(
            "store_id", "location_id", "variant_id", name="uq_inventory_levels_location_variant"
        ),
        UniqueConstraint(
            "store_id",
            "location_id",
            "product_id",
            "variant_id",
            "id",
            name="uq_inventory_levels_ledger_identity",
        ),
        Index(
            "ix_inventory_levels_store_product_variant",
            "store_id",
            "product_id",
            "variant_id",
            "id",
        ),
        Index("ix_inventory_levels_store_location", "store_id", "location_id", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    location_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    on_hand_quantity: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    reserved_quantity: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    safety_stock_quantity: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    low_stock_threshold: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    allow_backorder: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    stock_change_transaction_id: Mapped[int | None] = mapped_column(BigInteger)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))


class InventoryMovement(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "location_id", "product_id", "variant_id", "inventory_level_id"],
            [
                "inventory_levels.store_id",
                "inventory_levels.location_id",
                "inventory_levels.product_id",
                "inventory_levels.variant_id",
                "inventory_levels.id",
            ],
            name="fk_inventory_movements_level_identity",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "movement_type IN ('adjustment', 'transfer_out', 'transfer_in')",
            name="movement_type_allowed",
        ),
        CheckConstraint("quantity_delta <> 0", name="delta_nonzero"),
        CheckConstraint("resulting_level_version > 0", name="level_version_positive"),
        CheckConstraint(
            "(movement_type = 'transfer_out' AND quantity_delta < 0) OR "
            "(movement_type = 'transfer_in' AND quantity_delta > 0) OR "
            "movement_type = 'adjustment'",
            name="transfer_delta_sign",
        ),
        CheckConstraint(
            "reason_code IN ('opening_stock','manual_increase','manual_decrease',"
            "'stock_count_correction','damaged','returned','transfer_in','transfer_out')",
            name="reason_allowed",
        ),
        CheckConstraint(
            "(reason_code IN ('opening_stock','manual_increase','returned','transfer_in') "
            "AND quantity_delta > 0) OR "
            "(reason_code IN ('manual_decrease','damaged','transfer_out') "
            "AND quantity_delta < 0) OR "
            "(reason_code = 'stock_count_correction' AND quantity_delta <> 0)",
            name="reason_delta_sign",
        ),
        CheckConstraint(
            "(movement_type = 'transfer_out' AND reason_code = 'transfer_out') OR "
            "(movement_type = 'transfer_in' AND reason_code = 'transfer_in') OR "
            "(movement_type = 'adjustment' AND reason_code NOT IN ('transfer_in','transfer_out'))",
            name="reason_matches_type",
        ),
        CheckConstraint(
            "external_reference IS NULL OR "
            "external_reference ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$'",
            name="reference_valid",
        ),
        Index("ix_inventory_movements_store_level_id", "store_id", "inventory_level_id", "id"),
        Index("ix_inventory_movements_store_created_id", "store_id", "created_at", "id"),
        Index(
            "uq_inventory_movements_opening_once",
            "store_id",
            "inventory_level_id",
            unique=True,
            postgresql_where=text("reason_code = 'opening_stock'"),
        ),
        UniqueConstraint(
            "store_id",
            "inventory_level_id",
            "resulting_level_version",
            name="uq_inventory_movements_level_version",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    location_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    inventory_level_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(BigInteger, nullable=False)
    resulting_on_hand_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    resulting_level_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    external_reference: Mapped[str | None] = mapped_column(String(100))
    actor_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_inventory_movements_actor", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


class InventoryOperation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_operations"
    __table_args__ = (
        CheckConstraint("operation_type IN ('adjustment','transfer')", name="type_allowed"),
        CheckConstraint("idempotency_key ~ '^[A-Za-z0-9_-]{16,128}$'", name="key_valid"),
        CheckConstraint("request_hash ~ '^[a-f0-9]{64}$'", name="hash_valid"),
        UniqueConstraint("store_id", "idempotency_key", name="uq_inventory_operations_store_key"),
        Index("ix_inventory_operations_store_created_id", "store_id", "created_at", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_inventory_operations_store", ondelete="RESTRICT"),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(20), nullable=False)
    result: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
