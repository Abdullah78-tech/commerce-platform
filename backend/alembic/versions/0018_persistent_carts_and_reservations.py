"""Add store-scoped persistent carts and inventory reservations.

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CART_TABLES = (
    "carts",
    "cart_items",
    "inventory_reservations",
    "cart_events",
    "cart_idempotency_records",
)
READ_TABLES = (
    "products",
    "product_variants",
    "product_variant_prices",
    "price_lists",
    "store_currency_settings",
    "product_media_assignments",
    "media_assets",
    "product_options",
    "product_option_values",
    "product_variant_values",
    "product_category_assignments",
    "product_collection_assignments",
    "promotions",
    "promotion_scope_assignments",
    "inventory_locations",
    "inventory_levels",
)
CART_READ_TABLES = (
    "carts",
    "cart_items",
    "inventory_reservations",
    "cart_idempotency_records",
)
CART_VIEWS = ("cart_active_promotions", "cart_current_promotion_scopes")
SELECT_COLUMNS = {
    "products": "store_id, id, name, slug, status, deleted_at, published_at",
    "product_variants": (
        "store_id, product_id, id, status, deleted_at, minimum_quantity, "
        "quantity_step, quantity_scale"
    ),
    "product_variant_prices": (
        "store_id, product_id, product_variant_id, price_list_id, amount_minor"
    ),
    "price_lists": "store_id, id, currency_code, status, is_default, archived_at",
    "store_currency_settings": "store_id, default_currency_code",
    "product_media_assignments": (
        "store_id, product_id, asset_id, is_primary, alt_text, removed_at"
    ),
    "media_assets": (
        "store_id, id, status, archived_at, storage_key, byte_size, checksum_sha256, "
        "mime_type, width, height"
    ),
    "product_options": "store_id, product_id, id, status, display_name, sort_position",
    "product_option_values": (
        "store_id, product_id, id, option_id, status, display_name, sort_position"
    ),
    "product_variant_values": "store_id, product_id, variant_id, value_id",
    "product_category_assignments": "store_id, product_id, category_id, removed_at",
    "product_collection_assignments": "store_id, product_id, collection_id, removed_at",
    "inventory_locations": "store_id, id, status, fulfillment_priority",
    "inventory_levels": (
        "store_id, id, location_id, product_id, variant_id, on_hand_quantity, "
        "reserved_quantity, safety_stock_quantity, allow_backorder"
    ),
}
FUNCTIONS = (
    "guard_cart_lifecycle()",
    "guard_cart_item_lifecycle()",
    "guard_inventory_reservation_lifecycle()",
    "guard_cart_immutable_history()",
    "cart_lock_variant(uuid,uuid)",
    "cart_lock_inventory_levels(uuid,uuid)",
    "cart_adjust_inventory_level(uuid,uuid,bigint)",
)


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_inventory_levels_reservations_deferred"),
        "inventory_levels",
        type_="check",
    )
    op.create_check_constraint(
        "reserved_nonnegative",
        "inventory_levels",
        "reserved_quantity >= 0",
    )
    op.drop_constraint(
        op.f("ck_inventory_levels_reserved_bounded"),
        "inventory_levels",
        type_="check",
    )
    op.create_check_constraint(
        "reserved_bounded",
        "inventory_levels",
        "reserved_quantity <= greatest(on_hand_quantity, 0) OR allow_backorder",
    )

    op.create_table(
        "carts",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("csrf_token_digest", sa.String(64), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'active'"), nullable=False),
        sa.Column("coupon_code", sa.String(64), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reservation_hold_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("terminal_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('active','converted','expired','abandoned')", name="status_allowed"
        ),
        sa.CheckConstraint("token_digest ~ '^[a-f0-9]{64}$'", name="token_digest_format"),
        sa.CheckConstraint("csrf_token_digest ~ '^[a-f0-9]{64}$'", name="csrf_digest_format"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="currency_code_format"),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        sa.CheckConstraint("reservation_hold_until > created_at", name="hold_after_creation"),
        sa.CheckConstraint("reservation_hold_until <= expires_at", name="hold_before_expiry"),
        sa.CheckConstraint("updated_at >= created_at", name="updated_after_creation"),
        sa.CheckConstraint(
            "coupon_code IS NULL OR (coupon_code = upper(btrim(coupon_code)) "
            "AND coupon_code ~ '^[A-Z0-9][A-Z0-9_-]{2,63}$')",
            name="coupon_code_normalized",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND terminal_at IS NULL) OR "
            "(status <> 'active' AND terminal_at IS NOT NULL)",
            name="terminal_timestamp_matches",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"], ["stores.id"], name="fk_carts_store", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["currency_code"], ["currencies.code"], name="fk_carts_currency"),
        sa.PrimaryKeyConstraint("id", name="pk_carts"),
        sa.UniqueConstraint("store_id", "id", name="uq_carts_store_id_id"),
        sa.UniqueConstraint("store_id", "id", "currency_code", name="uq_carts_store_id_currency"),
        sa.UniqueConstraint("token_digest", name="uq_carts_token_digest"),
    )
    op.create_index(
        "ix_carts_store_status_expiry", "carts", ["store_id", "status", "expires_at", "id"]
    )

    op.create_table(
        "cart_items",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("unit_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'active'"), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removal_reason", sa.String(20), nullable=True),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.CheckConstraint("status IN ('active','removed')", name="status_allowed"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("unit_price_minor > 0", name="unit_price_positive"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="currency_code_format"),
        sa.CheckConstraint("updated_at >= added_at", name="updated_after_added"),
        sa.CheckConstraint(
            "(status = 'active' AND removed_at IS NULL AND removal_reason IS NULL) OR "
            "(status = 'removed' AND removed_at IS NOT NULL AND removal_reason IS NOT NULL)",
            name="removal_fields_match",
        ),
        sa.CheckConstraint(
            "removal_reason IS NULL OR removal_reason IN "
            "('removed','cleared','expired','abandoned','converted','unavailable')",
            name="removal_reason_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "cart_id", "currency_code"],
            ["carts.store_id", "carts.id", "carts.currency_code"],
            name="fk_cart_items_store_cart",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_cart_items_store_product_variant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["currency_code"],
            ["currencies.code"],
            name="fk_cart_items_currency",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cart_items"),
        sa.UniqueConstraint("store_id", "cart_id", "id", name="uq_cart_items_store_cart_id"),
        sa.UniqueConstraint(
            "store_id",
            "cart_id",
            "product_id",
            "variant_id",
            "id",
            name="uq_cart_items_reservation_identity",
        ),
    )
    op.create_index(
        "uq_cart_items_active_variant",
        "cart_items",
        ["store_id", "cart_id", "variant_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_cart_items_store_cart_status", "cart_items", ["store_id", "cart_id", "status", "id"]
    )

    op.create_table(
        "inventory_reservations",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("location_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inventory_level_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'active'"), nullable=False),
        sa.Column(
            "reserved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(20), nullable=True),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.CheckConstraint("status IN ('active','released','expired')", name="status_allowed"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint("expires_at > reserved_at", name="expiry_after_reservation"),
        sa.CheckConstraint(
            "(status = 'active' AND released_at IS NULL AND release_reason IS NULL) OR "
            "(status <> 'active' AND released_at IS NOT NULL AND release_reason IS NOT NULL)",
            name="release_fields_match",
        ),
        sa.CheckConstraint(
            "release_reason IS NULL OR release_reason IN "
            "('decreased','removed','cleared','expired','abandoned','converted','reallocated')",
            name="release_reason_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_inventory_reservations_store_cart",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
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
        sa.ForeignKeyConstraint(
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
        sa.PrimaryKeyConstraint("id", name="pk_inventory_reservations"),
        sa.UniqueConstraint("store_id", "id", name="uq_inventory_reservations_store_id"),
    )
    op.create_index(
        "uq_inventory_reservations_active_item_level",
        "inventory_reservations",
        ["store_id", "cart_item_id", "inventory_level_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "ix_inventory_reservations_expiry",
        "inventory_reservations",
        ["status", "expires_at", "store_id", "id"],
    )
    op.create_index(
        "ix_inventory_reservations_cart_item",
        "inventory_reservations",
        ["store_id", "cart_id", "cart_item_id", "status", "id"],
    )

    op.create_table(
        "cart_events",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column(
            "details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.CheckConstraint(
            "event_type IN ('created','item_added','item_changed','item_removed','cleared',"
            "'coupon_applied','coupon_removed','refreshed','reservation_expired','expired','abandoned')",
            name="event_type_allowed",
        ),
        sa.CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
        sa.CheckConstraint("octet_length(details::text) <= 8192", name="details_bounded"),
        sa.ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_cart_events_store_cart",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cart_events"),
    )
    op.create_index(
        "ix_cart_events_store_cart_created",
        "cart_events",
        ["store_id", "cart_id", "created_at", "id"],
    )

    op.create_table(
        "cart_idempotency_records",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("cart_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("response", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.CheckConstraint("idempotency_key ~ '^[A-Za-z0-9_-]{16,128}$'", name="key_valid"),
        sa.CheckConstraint("request_hash ~ '^[a-f0-9]{64}$'", name="request_hash_valid"),
        sa.CheckConstraint("operation ~ '^[a-z_]{3,32}$'", name="operation_valid"),
        sa.CheckConstraint("jsonb_typeof(response) = 'object'", name="response_object"),
        sa.CheckConstraint("octet_length(response::text) <= 262144", name="response_bounded"),
        sa.ForeignKeyConstraint(
            ["store_id", "cart_id"],
            ["carts.store_id", "carts.id"],
            name="fk_cart_idempotency_store_cart",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cart_idempotency_records"),
        sa.UniqueConstraint(
            "store_id", "cart_id", "idempotency_key", name="uq_cart_idempotency_key"
        ),
    )
    op.create_index(
        "ix_cart_idempotency_store_created",
        "cart_idempotency_records",
        ["store_id", "created_at", "id"],
    )

    _create_guards()
    _create_privileged_functions()
    _create_cart_views()
    for function in FUNCTIONS:
        op.execute(sa.text(f"ALTER FUNCTION {function} OWNER TO commerce_migration"))
    _grant_cart_privileges()


def _create_guards() -> None:
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_cart_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Carts are historical and cannot be deleted'
                    USING ERRCODE='23514', CONSTRAINT='ck_carts_delete_forbidden';
            END IF;
            IF OLD.store_id <> NEW.store_id OR OLD.id <> NEW.id
               OR OLD.token_digest <> NEW.token_digest OR OLD.currency_code <> NEW.currency_code
               OR OLD.created_at <> NEW.created_at OR OLD.expires_at <> NEW.expires_at THEN
                RAISE EXCEPTION 'Cart identity is immutable'
                    USING ERRCODE='23514', CONSTRAINT='ck_carts_identity_immutable';
            END IF;
            IF OLD.reservation_hold_until <> NEW.reservation_hold_until THEN
                IF OLD.status <> 'active' OR NEW.status <> 'active'
                   OR OLD.reservation_hold_until > pg_catalog.clock_timestamp()
                   OR NEW.reservation_hold_until <= OLD.reservation_hold_until
                   OR NEW.reservation_hold_until <= pg_catalog.clock_timestamp()
                   OR NEW.reservation_hold_until > NEW.expires_at
                   OR NEW.reservation_hold_until
                      > pg_catalog.clock_timestamp() + interval '1 day'
                   OR EXISTS (
                       SELECT 1 FROM public.inventory_reservations reservation
                       WHERE reservation.store_id = OLD.store_id
                         AND reservation.cart_id = OLD.id
                         AND reservation.status = 'active'
                   ) THEN
                    RAISE EXCEPTION 'Invalid reservation hold renewal'
                        USING ERRCODE='23514',
                              CONSTRAINT='ck_carts_reservation_hold_renewal';
                END IF;
            END IF;
            IF OLD.status <> 'active' AND NEW IS DISTINCT FROM OLD THEN
                RAISE EXCEPTION 'Terminal carts are immutable'
                    USING ERRCODE='23514', CONSTRAINT='ck_carts_terminal_immutable';
            END IF;
            IF OLD.status = 'active'
               AND NEW.status NOT IN ('active','converted','expired','abandoned') THEN
                RAISE EXCEPTION 'Invalid cart lifecycle transition'
                    USING ERRCODE='23514', CONSTRAINT='ck_carts_lifecycle_monotonic';
            END IF;
            IF NEW.version < OLD.version OR NEW.updated_at < OLD.updated_at THEN
                RAISE EXCEPTION 'Cart version and update time cannot move backwards'
                    USING ERRCODE='23514', CONSTRAINT='ck_carts_version_monotonic';
            END IF;
            RETURN NEW;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_cart_item_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Cart items are historical and cannot be deleted'
                    USING ERRCODE='23514', CONSTRAINT='ck_cart_items_delete_forbidden';
            END IF;
            IF OLD.store_id <> NEW.store_id OR OLD.cart_id <> NEW.cart_id
               OR OLD.id <> NEW.id OR OLD.product_id <> NEW.product_id
               OR OLD.variant_id <> NEW.variant_id OR OLD.currency_code <> NEW.currency_code
               OR OLD.added_at <> NEW.added_at THEN
                RAISE EXCEPTION 'Cart item identity is immutable'
                    USING ERRCODE='23514', CONSTRAINT='ck_cart_items_identity_immutable';
            END IF;
            IF OLD.status = 'removed' AND NEW IS DISTINCT FROM OLD THEN
                RAISE EXCEPTION 'Removed cart items are immutable'
                    USING ERRCODE='23514', CONSTRAINT='ck_cart_items_removed_immutable';
            END IF;
            IF OLD.status = 'active' AND NEW.status NOT IN ('active','removed') THEN
                RAISE EXCEPTION 'Invalid cart item lifecycle transition'
                    USING ERRCODE='23514', CONSTRAINT='ck_cart_items_lifecycle_monotonic';
            END IF;
            RETURN NEW;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_inventory_reservation_lifecycle() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Inventory reservations are historical and cannot be deleted'
                    USING ERRCODE='23514',
                          CONSTRAINT='ck_inventory_reservations_delete_forbidden';
            END IF;
            IF OLD.store_id <> NEW.store_id OR OLD.cart_id <> NEW.cart_id OR OLD.id <> NEW.id
               OR OLD.cart_item_id <> NEW.cart_item_id OR OLD.product_id <> NEW.product_id
               OR OLD.variant_id <> NEW.variant_id OR OLD.location_id <> NEW.location_id
               OR OLD.inventory_level_id <> NEW.inventory_level_id
               OR OLD.quantity <> NEW.quantity OR OLD.reserved_at <> NEW.reserved_at THEN
                RAISE EXCEPTION 'Reservation identity and quantity are immutable'
                    USING ERRCODE='23514',
                          CONSTRAINT='ck_inventory_reservations_identity_immutable';
            END IF;
            IF OLD.status <> 'active' AND NEW IS DISTINCT FROM OLD THEN
                RAISE EXCEPTION 'Released reservations are immutable'
                    USING ERRCODE='23514',
                          CONSTRAINT='ck_inventory_reservations_released_immutable';
            END IF;
            IF OLD.status = 'active' AND NEW.status NOT IN ('active','released','expired') THEN
                RAISE EXCEPTION 'Invalid reservation lifecycle transition'
                    USING ERRCODE='23514',
                          CONSTRAINT='ck_inventory_reservations_lifecycle_monotonic';
            END IF;
            IF OLD.status = 'active' AND NEW.status = 'active'
               AND NEW.expires_at < OLD.expires_at THEN
                RAISE EXCEPTION 'Reservation expiry cannot move backwards'
                    USING ERRCODE='23514', CONSTRAINT='ck_inventory_reservations_expiry_monotonic';
            END IF;
            RETURN NEW;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_cart_immutable_history() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        BEGIN
            RAISE EXCEPTION 'Cart history is immutable'
                USING ERRCODE='23514', CONSTRAINT='ck_cart_history_immutable';
        END $$
    """)
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER tr_carts_lifecycle BEFORE UPDATE OR DELETE ON carts "
            "FOR EACH ROW EXECUTE FUNCTION guard_cart_lifecycle()"
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER tr_cart_items_lifecycle BEFORE UPDATE OR DELETE ON cart_items "
            "FOR EACH ROW EXECUTE FUNCTION guard_cart_item_lifecycle()"
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER tr_inventory_reservations_lifecycle BEFORE UPDATE OR DELETE "
            "ON inventory_reservations FOR EACH ROW EXECUTE FUNCTION "
            "guard_inventory_reservation_lifecycle()"
        )
    )
    for table in ("cart_events", "cart_idempotency_records"):
        op.execute(
            sa.text(
                f"CREATE TRIGGER tr_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION guard_cart_immutable_history()"
            )
        )


def _create_privileged_functions() -> None:
    op.execute(
        sa.text("""
        CREATE FUNCTION cart_lock_variant(p_store_id uuid, p_variant_id uuid) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE selected_product_id uuid;
        BEGIN
            PERFORM 1 FROM public.stores WHERE id = p_store_id FOR UPDATE;
            SELECT product_id INTO selected_product_id
            FROM public.product_variants
            WHERE store_id = p_store_id AND id = p_variant_id;
            IF selected_product_id IS NULL THEN RETURN false; END IF;
            PERFORM 1 FROM public.products
            WHERE store_id = p_store_id AND id = selected_product_id FOR UPDATE;
            PERFORM 1 FROM public.product_variants
            WHERE store_id = p_store_id AND product_id = selected_product_id AND id = p_variant_id
            FOR UPDATE;
            RETURN true;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION cart_lock_inventory_levels(p_store_id uuid, p_variant_id uuid) RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        BEGIN
            PERFORM 1 FROM public.inventory_levels
            WHERE store_id = p_store_id AND variant_id = p_variant_id
            ORDER BY id FOR UPDATE;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION cart_adjust_inventory_level(
            p_store_id uuid, p_inventory_level_id uuid, p_delta bigint
        ) RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE current_reserved bigint;
        DECLARE current_on_hand bigint;
        DECLARE current_safety_stock bigint;
        DECLARE current_allow_backorder boolean;
        DECLARE location_status text;
        DECLARE next_reserved bigint;
        BEGIN
            IF p_delta = 0 THEN RAISE EXCEPTION 'Reservation delta must be nonzero'; END IF;
            SELECT level.reserved_quantity, level.on_hand_quantity,
                   level.safety_stock_quantity, level.allow_backorder, location.status
            INTO current_reserved, current_on_hand, current_safety_stock,
                 current_allow_backorder, location_status
            FROM public.inventory_levels level
            JOIN public.inventory_locations location
              ON location.store_id = level.store_id AND location.id = level.location_id
            WHERE level.store_id = p_store_id AND level.id = p_inventory_level_id
            FOR UPDATE OF level;
            IF NOT FOUND THEN RAISE EXCEPTION 'Inventory level unavailable'; END IF;
            next_reserved := current_reserved + p_delta;
            IF next_reserved < 0 THEN
                RAISE EXCEPTION 'Reservation release exceeds active quantity';
            END IF;
            IF p_delta > 0 AND location_status <> 'active' THEN
                RAISE EXCEPTION 'Inventory location unavailable';
            END IF;
            IF p_delta > 0 AND NOT current_allow_backorder
               AND next_reserved > greatest(
                   current_on_hand - current_safety_stock, 0
               ) THEN
                RAISE EXCEPTION 'Insufficient inventory' USING ERRCODE='23514';
            END IF;
            UPDATE public.inventory_levels
            SET reserved_quantity = next_reserved, version = version + 1,
                updated_at = pg_catalog.clock_timestamp()
            WHERE store_id = p_store_id AND id = p_inventory_level_id;
            RETURN next_reserved;
        END $$
    """)
    )


def _create_cart_views() -> None:
    op.execute(
        sa.text("""
        CREATE VIEW cart_active_promotions WITH (security_barrier=true) AS
        SELECT id, store_id, promotion_type, priority, stackable, eligibility_mode,
               reward_scope_mode, currency_code, percentage_basis_points,
               fixed_amount_minor, buy_quantity, get_quantity,
               minimum_qualifying_quantity, minimum_subtotal_minor,
               maximum_discounted_units, maximum_discount_amount_minor,
               coupon_code, starts_at, ends_at
        FROM promotions
        WHERE status = 'active'
        """)
    )
    op.execute(
        sa.text("""
        CREATE VIEW cart_current_promotion_scopes WITH (security_barrier=true) AS
        SELECT id, store_id, promotion_id, scope_role, scope_type, product_id,
               variant_id, category_id, collection_id
        FROM promotion_scope_assignments
        WHERE removed_at IS NULL
        """)
    )


def _grant_cart_privileges() -> None:
    for function in FUNCTIONS:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON FUNCTION {function} FROM PUBLIC, "
                "commerce_runtime, commerce_auth, commerce_storefront, "
                "commerce_storefront_app, commerce_cart_app"
            )
        )
    for table in CART_TABLES:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC, commerce_runtime, "
                "commerce_auth, commerce_storefront, commerce_storefront_app, "
                "commerce_cart_app"
            )
        )
    for table in READ_TABLES:
        op.execute(
            sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_cart, commerce_cart_app")
        )
    for view in CART_VIEWS:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON TABLE {view} FROM PUBLIC, commerce_runtime, "
                "commerce_auth, commerce_storefront, commerce_storefront_app, "
                "commerce_cart, commerce_cart_app"
            )
        )
    if set(SELECT_COLUMNS) != set(READ_TABLES) - {"promotions", "promotion_scope_assignments"}:
        raise RuntimeError("Cart SELECT grant declaration is incomplete")
    for table, columns in SELECT_COLUMNS.items():
        op.execute(sa.text(f"GRANT SELECT ({columns}) ON TABLE {table} TO commerce_cart"))
    op.execute(
        sa.text("GRANT SELECT ON TABLE " + ", ".join(CART_READ_TABLES) + " TO commerce_cart")
    )
    op.execute(sa.text("GRANT SELECT ON TABLE " + ", ".join(CART_VIEWS) + " TO commerce_cart"))
    op.execute(
        sa.text(
            "GRANT INSERT ON TABLE carts, cart_items, inventory_reservations, "
            "cart_events, cart_idempotency_records TO commerce_cart"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (csrf_token_digest, status, coupon_code, version, updated_at, "
            "terminal_at, reservation_hold_until) ON TABLE carts TO commerce_cart"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (quantity, unit_price_minor, status, updated_at, "
            "removed_at, removal_reason) ON TABLE cart_items TO commerce_cart"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (status, expires_at, released_at, release_reason) "
            "ON TABLE inventory_reservations TO commerce_cart"
        )
    )
    for function in (
        "cart_lock_variant(uuid,uuid)",
        "cart_lock_inventory_levels(uuid,uuid)",
        "cart_adjust_inventory_level(uuid,uuid,bigint)",
    ):
        op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {function} TO commerce_cart"))


def downgrade() -> None:
    for table, columns in SELECT_COLUMNS.items():
        op.execute(sa.text(f"REVOKE SELECT ({columns}) ON TABLE {table} FROM commerce_cart"))
    for view in reversed(CART_VIEWS):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {view} FROM commerce_cart"))
        op.execute(sa.text(f"DROP VIEW {view}"))
    for function in (
        "cart_adjust_inventory_level(uuid,uuid,bigint)",
        "cart_lock_inventory_levels(uuid,uuid)",
        "cart_lock_variant(uuid,uuid)",
    ):
        op.execute(sa.text(f"REVOKE EXECUTE ON FUNCTION {function} FROM commerce_cart"))
    for table in reversed(CART_TABLES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_cart"))
        op.drop_table(table)
    for function in reversed(FUNCTIONS):
        op.execute(sa.text(f"DROP FUNCTION {function}"))
    op.execute(
        sa.text(
            "UPDATE inventory_levels SET reserved_quantity=0, version=version+1, "
            "updated_at=clock_timestamp() WHERE reserved_quantity<>0"
        )
    )
    op.drop_constraint(
        op.f("ck_inventory_levels_reserved_bounded"),
        "inventory_levels",
        type_="check",
    )
    op.create_check_constraint(
        "reserved_bounded",
        "inventory_levels",
        "reserved_quantity <= greatest(on_hand_quantity, 0)",
    )
    op.drop_constraint(
        op.f("ck_inventory_levels_reserved_nonnegative"),
        "inventory_levels",
        type_="check",
    )
    op.create_check_constraint("reservations_deferred", "inventory_levels", "reserved_quantity = 0")
