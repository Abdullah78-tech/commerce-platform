"""Store-scoped anonymous carts, immutable events, and inventory reservations."""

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


class Cart(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active','converted','expired','abandoned')", name="status_allowed"
        ),
        CheckConstraint("token_digest ~ '^[a-f0-9]{64}$'", name="token_digest_format"),
        CheckConstraint("csrf_token_digest ~ '^[a-f0-9]{64}$'", name="csrf_digest_format"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="currency_code_format"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        CheckConstraint("reservation_hold_until > created_at", name="hold_after_creation"),
        CheckConstraint("reservation_hold_until <= expires_at", name="hold_before_expiry"),
        CheckConstraint("updated_at >= created_at", name="updated_after_creation"),
        CheckConstraint(
            "coupon_code IS NULL OR (coupon_code = upper(btrim(coupon_code)) "
            "AND coupon_code ~ '^[A-Z0-9][A-Z0-9_-]{2,63}$')",
            name="coupon_code_normalized",
        ),
        CheckConstraint(
            "(status = 'active' AND terminal_at IS NULL) OR "
            "(status <> 'active' AND terminal_at IS NOT NULL)",
            name="terminal_timestamp_matches",
        ),
        UniqueConstraint("store_id", "id", name="uq_carts_store_id_id"),
        UniqueConstraint("store_id", "id", "currency_code", name="uq_carts_store_id_currency"),
        UniqueConstraint("token_digest", name="uq_carts_token_digest"),
        Index("ix_carts_store_status_expiry", "store_id", "status", "expires_at", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_carts_store", ondelete="RESTRICT"),
        nullable=False,
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_token_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    currency_code: Mapped[str] = mapped_column(
        String(3), ForeignKey("currencies.code", name="fk_carts_currency"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))
    coupon_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reservation_hold_until: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CartItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "cart_id", "currency_code"],
            ["carts.store_id", "carts.id", "carts.currency_code"],
            name="fk_cart_items_store_cart",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_cart_items_store_product_variant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["currency_code"],
            ["currencies.code"],
            name="fk_cart_items_currency",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('active','removed')", name="status_allowed"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_minor > 0", name="unit_price_positive"),
        CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="currency_code_format"),
        CheckConstraint("updated_at >= added_at", name="updated_after_added"),
        CheckConstraint(
            "(status = 'active' AND removed_at IS NULL AND removal_reason IS NULL) OR "
            "(status = 'removed' AND removed_at IS NOT NULL AND removal_reason IS NOT NULL)",
            name="removal_fields_match",
        ),
        CheckConstraint(
            "removal_reason IS NULL OR removal_reason IN "
            "('removed','cleared','expired','abandoned','converted','unavailable')",
            name="removal_reason_allowed",
        ),
        UniqueConstraint("store_id", "cart_id", "id", name="uq_cart_items_store_cart_id"),
        UniqueConstraint(
            "store_id",
            "cart_id",
            "product_id",
            "variant_id",
            "id",
            name="uq_cart_items_reservation_identity",
        ),
        Index(
            "uq_cart_items_active_variant",
            "store_id",
            "cart_id",
            "variant_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_cart_items_store_cart_status", "store_id", "cart_id", "status", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    cart_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removal_reason: Mapped[str | None] = mapped_column(String(20))


class InventoryReservation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_reservations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_inventory_reservations_store_cart",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "cart_id", "product_id", "variant_id", "cart_item_id"],
            [
                "cart_items.store_id",
                "cart_items.cart_id",
                "cart_items.product_id",
                "cart_items.variant_id",
                "cart_items.id",
            ],
            name="fk_inventory_reservations_cart_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "location_id", "product_id", "variant_id", "inventory_level_id"],
            [
                "inventory_levels.store_id",
                "inventory_levels.location_id",
                "inventory_levels.product_id",
                "inventory_levels.variant_id",
                "inventory_levels.id",
            ],
            name="fk_inventory_reservations_level",
            ondelete="RESTRICT",
        ),
        CheckConstraint("status IN ('active','released','expired')", name="status_allowed"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("expires_at > reserved_at", name="expiry_after_reservation"),
        CheckConstraint(
            "(status = 'active' AND released_at IS NULL AND release_reason IS NULL) OR "
            "(status <> 'active' AND released_at IS NOT NULL AND release_reason IS NOT NULL)",
            name="release_fields_match",
        ),
        CheckConstraint(
            "release_reason IS NULL OR release_reason IN "
            "('decreased','removed','cleared','expired','abandoned','converted','reallocated')",
            name="release_reason_allowed",
        ),
        UniqueConstraint("store_id", "id", name="uq_inventory_reservations_store_id"),
        Index(
            "uq_inventory_reservations_active_item_level",
            "store_id",
            "cart_item_id",
            "inventory_level_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_inventory_reservations_expiry", "status", "expires_at", "store_id", "id"),
        Index(
            "ix_inventory_reservations_cart_item",
            "store_id",
            "cart_id",
            "cart_item_id",
            "status",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    cart_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    cart_item_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    location_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    inventory_level_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(20))


class CartEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "cart_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_cart_events_store_cart",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "event_type IN ('created','item_added','item_changed','item_removed','cleared',"
            "'coupon_applied','coupon_removed','refreshed','reservation_expired','expired','abandoned')",
            name="event_type_allowed",
        ),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
        CheckConstraint("octet_length(details::text) <= 8192", name="details_bounded"),
        Index("ix_cart_events_store_cart_created", "store_id", "cart_id", "created_at", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    cart_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


class CartIdempotencyRecord(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "cart_idempotency_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_cart_idempotency_store_cart",
            ondelete="RESTRICT",
        ),
        CheckConstraint("idempotency_key ~ '^[A-Za-z0-9_-]{16,128}$'", name="key_valid"),
        CheckConstraint("request_hash ~ '^[a-f0-9]{64}$'", name="request_hash_valid"),
        CheckConstraint("operation ~ '^[a-z_]{3,32}$'", name="operation_valid"),
        CheckConstraint("jsonb_typeof(response) = 'object'", name="response_object"),
        CheckConstraint("octet_length(response::text) <= 262144", name="response_bounded"),
        UniqueConstraint("store_id", "cart_id", "idempotency_key", name="uq_cart_idempotency_key"),
        Index("ix_cart_idempotency_store_created", "store_id", "created_at", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    cart_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    response: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
