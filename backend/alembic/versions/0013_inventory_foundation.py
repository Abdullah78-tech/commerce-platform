"""Add store-owned multi-location inventory and immutable movements.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAMES = (
    "inventory_locations",
    "inventory_levels",
    "inventory_movements",
    "inventory_operations",
)

# Frozen PostgreSQL DDL snapshot; ORM changes must not alter this migration.
DDL = (
    (
        "CREATE TABLE inventory_locations (\n\tstore_id UUID NOT NULL, \n\tcode VARCHAR(32) N"
        "OT NULL, \n\tname VARCHAR(120) NOT NULL, \n\tstatus VARCHAR(20) DEFAULT 'active' NOT"
        " NULL, \n\tfulfillment_priority BIGINT DEFAULT 0 NOT NULL, \n\tversion BIGINT DEFAUL"
        "T 1 NOT NULL, \n\tarchived_at TIMESTAMP WITH TIME ZONE, \n\tid UUID DEFAULT uuidv7()"
        " NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT N"
        "ULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, \n"
        "\tCONSTRAINT pk_inventory_locations PRIMARY KEY (id), \n\tCONSTRAINT ck_inventory_l"
        "ocations_code_normalized CHECK (code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'), \n\tCONSTRAI"
        "NT ck_inventory_locations_name_valid CHECK (name = btrim(name) AND name <> ''), "
        "\n\tCONSTRAINT ck_inventory_locations_status_allowed CHECK (status IN ('active', '"
        "archived')), \n\tCONSTRAINT ck_inventory_locations_archive_timestamp_matches CHECK"
        " ((status = 'archived') = (archived_at IS NOT NULL)), \n\tCONSTRAINT ck_inventory_"
        "locations_priority_bounded CHECK (fulfillment_priority BETWEEN 0 AND 10000), \n\tC"
        "ONSTRAINT ck_inventory_locations_version_positive CHECK (version > 0), \n\tCONSTRA"
        "INT ck_inventory_locations_updated_after_created CHECK (updated_at >= created_at"
        "), \n\tCONSTRAINT ck_inventory_locations_archived_after_created CHECK (archived_at"
        " IS NULL OR archived_at >= created_at), \n\tCONSTRAINT uq_inventory_locations_stor"
        "e_id UNIQUE (store_id, id), \n\tCONSTRAINT uq_inventory_locations_store_code UNIQU"
        "E (store_id, code), \n\tCONSTRAINT fk_inventory_locations_store FOREIGN KEY(store_"
        "id) REFERENCES stores (id) ON DELETE RESTRICT\n);"
    ),
    (
        "CREATE INDEX ix_inventory_locations_store_status_priority ON inventory_locations"
        " (store_id, status, fulfillment_priority, id);"
    ),
    (
        "CREATE TABLE inventory_levels (\n\tstore_id UUID NOT NULL, \n\tlocation_id UUID NOT "
        "NULL, \n\tproduct_id UUID NOT NULL, \n\tvariant_id UUID NOT NULL, \n\ton_hand_quantity"
        " BIGINT DEFAULT 0 NOT NULL, \n\treserved_quantity BIGINT DEFAULT 0 NOT NULL, \n\tsaf"
        "ety_stock_quantity BIGINT DEFAULT 0 NOT NULL, \n\tlow_stock_threshold BIGINT DEFAU"
        "LT 0 NOT NULL, \n\tallow_backorder BOOLEAN DEFAULT false NOT NULL, \n\tstock_change_"
        "transaction_id BIGINT, \n\tversion BIGINT DEFAULT 1 NOT NULL, \n\tid UUID DEFAULT uu"
        "idv7() NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP"
        " NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT N"
        "ULL, \n\tCONSTRAINT pk_inventory_levels PRIMARY KEY (id), \n\tCONSTRAINT fk_inventor"
        "y_levels_store_location FOREIGN KEY(store_id, location_id) REFERENCES inventory_"
        "locations (store_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_inventory_levels_st"
        "ore_product_variant FOREIGN KEY(store_id, product_id, variant_id) REFERENCES pro"
        "duct_variants (store_id, product_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT ck_inv"
        "entory_levels_reservations_deferred CHECK (reserved_quantity = 0), \n\tCONSTRAINT "
        "ck_inventory_levels_negative_requires_backorder CHECK (on_hand_quantity >= 0 OR "
        "allow_backorder), \n\tCONSTRAINT ck_inventory_levels_reserved_bounded CHECK (reser"
        "ved_quantity <= greatest(on_hand_quantity, 0)), \n\tCONSTRAINT ck_inventory_levels"
        "_safety_nonnegative CHECK (safety_stock_quantity >= 0), \n\tCONSTRAINT ck_inventor"
        "y_levels_threshold_nonnegative CHECK (low_stock_threshold >= 0), \n\tCONSTRAINT ck"
        "_inventory_levels_version_positive CHECK (version > 0), \n\tCONSTRAINT ck_inventor"
        "y_levels_updated_after_created CHECK (updated_at >= created_at), \n\tCONSTRAINT uq"
        "_inventory_levels_store_id UNIQUE (store_id, id), \n\tCONSTRAINT uq_inventory_leve"
        "ls_location_variant UNIQUE (store_id, location_id, variant_id), \n\tCONSTRAINT uq_"
        "inventory_levels_ledger_identity UNIQUE (store_id, location_id, product_id, vari"
        "ant_id, id)\n);"
    ),
    (
        "CREATE INDEX ix_inventory_levels_store_location ON inventory_levels (store_id, l"
        "ocation_id, id);"
    ),
    (
        "CREATE INDEX ix_inventory_levels_store_product_variant ON inventory_levels (stor"
        "e_id, product_id, variant_id, id);"
    ),
    (
        "CREATE TABLE inventory_movements (\n\tstore_id UUID NOT NULL, \n\tlocation_id UUID N"
        "OT NULL, \n\tproduct_id UUID NOT NULL, \n\tvariant_id UUID NOT NULL, \n\tinventory_lev"
        "el_id UUID NOT NULL, \n\tmovement_type VARCHAR(20) NOT NULL, \n\tquantity_delta BIGI"
        "NT NOT NULL, \n\tresulting_on_hand_quantity BIGINT NOT NULL, \n\tresulting_level_ver"
        "sion BIGINT NOT NULL, \n\treason_code VARCHAR(32) NOT NULL, \n\texternal_reference V"
        "ARCHAR(100), \n\tactor_user_id UUID NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZON"
        "E DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tid UUID DEFAULT uuidv7() NOT NULL, \n\tCON"
        "STRAINT pk_inventory_movements PRIMARY KEY (id), \n\tCONSTRAINT fk_inventory_movem"
        "ents_level_identity FOREIGN KEY(store_id, location_id, product_id, variant_id, i"
        "nventory_level_id) REFERENCES inventory_levels (store_id, location_id, product_i"
        "d, variant_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT ck_inventory_movements_movem"
        "ent_type_allowed CHECK (movement_type IN ('adjustment', 'transfer_out', 'transfe"
        "r_in')), \n\tCONSTRAINT ck_inventory_movements_delta_nonzero CHECK (quantity_delta"
        " <> 0), \n\tCONSTRAINT ck_inventory_movements_level_version_positive CHECK (result"
        "ing_level_version > 0), \n\tCONSTRAINT ck_inventory_movements_transfer_delta_sign "
        "CHECK ((movement_type = 'transfer_out' AND quantity_delta < 0) OR (movement_type"
        " = 'transfer_in' AND quantity_delta > 0) OR movement_type = 'adjustment'), \n\tCON"
        "STRAINT ck_inventory_movements_reason_allowed CHECK (reason_code IN ('opening_st"
        "ock','manual_increase','manual_decrease','stock_count_correction','damaged','ret"
        "urned','transfer_in','transfer_out')), \n\tCONSTRAINT ck_inventory_movements_reaso"
        "n_delta_sign CHECK ((reason_code IN ('opening_stock','manual_increase','returned"
        "','transfer_in') AND quantity_delta > 0) OR (reason_code IN ('manual_decrease','"
        "damaged','transfer_out') AND quantity_delta < 0) OR (reason_code = 'stock_count_"
        "correction' AND quantity_delta <> 0)), \n\tCONSTRAINT ck_inventory_movements_reaso"
        "n_matches_type CHECK ((movement_type = 'transfer_out' AND reason_code = 'transfe"
        "r_out') OR (movement_type = 'transfer_in' AND reason_code = 'transfer_in') OR (m"
        "ovement_type = 'adjustment' AND reason_code NOT IN ('transfer_in','transfer_out'"
        "))), \n\tCONSTRAINT ck_inventory_movements_reference_valid CHECK (external_referen"
        "ce IS NULL OR external_reference ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$'), \n\tCONST"
        "RAINT uq_inventory_movements_level_version UNIQUE (store_id, inventory_level_id,"
        " resulting_level_version), \n\tCONSTRAINT fk_inventory_movements_actor FOREIGN KEY"
        "(actor_user_id) REFERENCES users (id) ON DELETE RESTRICT\n);"
    ),
    (
        "CREATE INDEX ix_inventory_movements_store_created_id ON inventory_movements (sto"
        "re_id, created_at, id);"
    ),
    (
        "CREATE INDEX ix_inventory_movements_store_level_id ON inventory_movements (store"
        "_id, inventory_level_id, id);"
    ),
    (
        "CREATE UNIQUE INDEX uq_inventory_movements_opening_once ON inventory_movements ("
        "store_id, inventory_level_id) WHERE reason_code = 'opening_stock';"
    ),
    (
        "CREATE TABLE inventory_operations (\n\tstore_id UUID NOT NULL, \n\tidempotency_key V"
        "ARCHAR(128) NOT NULL, \n\trequest_hash VARCHAR(64) NOT NULL, \n\toperation_type VARC"
        "HAR(20) NOT NULL, \n\tresult JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE"
        " DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tid UUID DEFAULT uuidv7() NOT NULL, \n\tCONS"
        "TRAINT pk_inventory_operations PRIMARY KEY (id), \n\tCONSTRAINT ck_inventory_opera"
        "tions_type_allowed CHECK (operation_type IN ('adjustment','transfer')), \n\tCONSTR"
        "AINT ck_inventory_operations_key_valid CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{"
        "16,128}$'), \n\tCONSTRAINT ck_inventory_operations_hash_valid CHECK (request_hash "
        "~ '^[a-f0-9]{64}$'), \n\tCONSTRAINT uq_inventory_operations_store_key UNIQUE (stor"
        "e_id, idempotency_key), \n\tCONSTRAINT fk_inventory_operations_store FOREIGN KEY(s"
        "tore_id) REFERENCES stores (id) ON DELETE RESTRICT\n);"
    ),
    (
        "CREATE INDEX ix_inventory_operations_store_created_id ON inventory_operations (s"
        "tore_id, created_at, id);"
    ),
)

LEVEL_GUARDS = (
    """
    CREATE FUNCTION inventory_location_lifecycle_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NEW.code IS DISTINCT FROM OLD.code OR
           (OLD.status = 'archived' AND
            (NEW.status <> 'archived' OR NEW.archived_at IS DISTINCT FROM OLD.archived_at))
        THEN
            RAISE EXCEPTION 'Inventory location code and archival are immutable'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_inventory_locations_immutable_lifecycle';
        END IF;
        IF NEW.status = 'archived' AND OLD.status <> 'archived' AND EXISTS (
            SELECT 1 FROM public.inventory_levels AS level
            WHERE level.store_id = NEW.store_id AND level.location_id = NEW.id
              AND (level.on_hand_quantity <> 0 OR level.reserved_quantity <> 0)
        ) THEN
            RAISE EXCEPTION 'Inventory location contains stock'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_inventory_locations_empty_before_archive';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_inventory_location_lifecycle_guard
    BEFORE UPDATE ON inventory_locations
    FOR EACH ROW EXECUTE FUNCTION inventory_location_lifecycle_guard();
    """,
    """
    CREATE FUNCTION inventory_level_insert_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NEW.on_hand_quantity <> 0 OR NEW.version <> 1 THEN
            RAISE EXCEPTION 'Inventory level must start at zero stock and version one'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_inventory_levels_initial_state';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_inventory_level_insert_guard
    BEFORE INSERT ON inventory_levels
    FOR EACH ROW EXECUTE FUNCTION inventory_level_insert_guard();
    """,
    """
    CREATE FUNCTION inventory_level_active_location_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NEW.on_hand_quantity IS DISTINCT FROM OLD.on_hand_quantity AND NOT EXISTS (
            SELECT 1 FROM public.inventory_locations AS location
            WHERE location.store_id = NEW.store_id AND location.id = NEW.location_id
              AND location.status = 'active'
        ) THEN
            RAISE EXCEPTION 'Archived inventory location cannot change stock'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_inventory_levels_active_location';
        END IF;
        IF NEW.on_hand_quantity IS DISTINCT FROM OLD.on_hand_quantity THEN
            NEW.stock_change_transaction_id := pg_catalog.txid_current();
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_inventory_level_active_location_guard
    BEFORE UPDATE OF on_hand_quantity ON inventory_levels
    FOR EACH ROW EXECUTE FUNCTION inventory_level_active_location_guard();
    """,
    """
    CREATE FUNCTION inventory_level_movement_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NEW.on_hand_quantity IS DISTINCT FROM OLD.on_hand_quantity THEN
            IF NEW.version <> OLD.version + 1 OR NOT EXISTS (
                SELECT 1 FROM public.inventory_movements AS movement
                WHERE movement.store_id = NEW.store_id
                  AND movement.inventory_level_id = NEW.id
                  AND movement.resulting_level_version = NEW.version
                  AND movement.quantity_delta = NEW.on_hand_quantity - OLD.on_hand_quantity
                  AND movement.resulting_on_hand_quantity = NEW.on_hand_quantity
            ) THEN
                RAISE EXCEPTION 'Inventory movement is required for a stock change'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'ck_inventory_levels_movement_required';
            END IF;
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE CONSTRAINT TRIGGER tr_inventory_level_movement_required
    AFTER UPDATE OF on_hand_quantity ON inventory_levels
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION inventory_level_movement_guard();
    """,
    """
    CREATE FUNCTION inventory_movement_level_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous_balance bigint;
    BEGIN
        SELECT COALESCE((
            SELECT movement.resulting_on_hand_quantity
            FROM public.inventory_movements AS movement
            WHERE movement.store_id = NEW.store_id
              AND movement.inventory_level_id = NEW.inventory_level_id
              AND movement.resulting_level_version < NEW.resulting_level_version
            ORDER BY movement.resulting_level_version DESC
            LIMIT 1
        ), 0) INTO previous_balance;

        IF NOT EXISTS (
            SELECT 1 FROM public.inventory_levels AS level
            WHERE level.id = NEW.inventory_level_id
              AND level.store_id = NEW.store_id
              AND level.location_id = NEW.location_id
              AND level.product_id = NEW.product_id
              AND level.variant_id = NEW.variant_id
              AND level.on_hand_quantity = NEW.resulting_on_hand_quantity
              AND level.version = NEW.resulting_level_version
              AND level.stock_change_transaction_id = pg_catalog.txid_current()
        ) OR NEW.quantity_delta IS DISTINCT FROM
            NEW.resulting_on_hand_quantity - previous_balance THEN
            RAISE EXCEPTION 'Inventory movement must match a stock change in this transaction'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'ck_inventory_movements_level_change_required';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE CONSTRAINT TRIGGER tr_inventory_movement_level_change_required
    AFTER INSERT ON inventory_movements
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION inventory_movement_level_guard();
    """,
)


def upgrade() -> None:
    for statement in DDL:
        op.execute(sa.text(statement))
    for statement in LEVEL_GUARDS:
        op.execute(sa.text(statement))
    for function in (
        "inventory_location_lifecycle_guard",
        "inventory_level_insert_guard",
        "inventory_level_active_location_guard",
        "inventory_level_movement_guard",
        "inventory_movement_level_guard",
    ):
        op.execute(
            sa.text(
                f"REVOKE ALL ON FUNCTION {function}() FROM PUBLIC, commerce_runtime, commerce_auth"
            )
        )
    for table in TABLE_NAMES:
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC, commerce_auth"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON TABLE {table} TO commerce_runtime"))
    op.execute(
        sa.text(
            "GRANT UPDATE (name, status, fulfillment_priority, version, updated_at, archived_at) "
            "ON TABLE inventory_locations TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (on_hand_quantity, safety_stock_quantity, low_stock_threshold, "
            "allow_backorder, version, updated_at) ON TABLE inventory_levels TO commerce_runtime"
        )
    )


def downgrade() -> None:
    for table in reversed(TABLE_NAMES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_runtime"))
        op.execute(sa.text(f"DROP TABLE {table}"))
    for function in (
        "inventory_movement_level_guard",
        "inventory_level_movement_guard",
        "inventory_level_active_location_guard",
        "inventory_level_insert_guard",
        "inventory_location_lifecycle_guard",
    ):
        op.execute(sa.text(f"DROP FUNCTION {function}()"))
