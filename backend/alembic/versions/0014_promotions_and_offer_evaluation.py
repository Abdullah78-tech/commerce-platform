"""Add store-scoped promotions and historical eligibility assignments.

Revision ID: 0014
Revises: 0013
"""

# ruff: noqa: E501 -- frozen compiled DDL must remain byte-for-byte comparable

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAMES = ("promotions", "promotion_scope_assignments")

# Frozen PostgreSQL DDL snapshot; ORM changes must not alter this migration.
DDL = (
    """CREATE TABLE promotions (
	store_id UUID NOT NULL,
	name VARCHAR(160) NOT NULL,
	description VARCHAR(500),
	promotion_type VARCHAR(24) NOT NULL,
	status VARCHAR(16) DEFAULT 'draft' NOT NULL,
	currency_code VARCHAR(3) NOT NULL,
	percentage_basis_points INTEGER,
	fixed_amount_minor BIGINT,
	buy_quantity BIGINT,
	get_quantity BIGINT,
	starts_at TIMESTAMP WITH TIME ZONE NOT NULL,
	ends_at TIMESTAMP WITH TIME ZONE,
	priority INTEGER DEFAULT 0 NOT NULL,
	stackable BOOLEAN DEFAULT false NOT NULL,
	eligibility_mode VARCHAR(16) DEFAULT 'store_wide' NOT NULL,
	reward_scope_mode VARCHAR(16) DEFAULT 'qualifying' NOT NULL,
	coupon_code VARCHAR(64),
	minimum_qualifying_quantity BIGINT DEFAULT 1 NOT NULL,
	minimum_subtotal_minor BIGINT DEFAULT 0 NOT NULL,
	maximum_discounted_units BIGINT,
	maximum_discount_amount_minor BIGINT,
	version BIGINT DEFAULT 1 NOT NULL,
	created_by_user_id UUID NOT NULL,
	archived_at TIMESTAMP WITH TIME ZONE,
	id UUID DEFAULT uuidv7() NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
	CONSTRAINT pk_promotions PRIMARY KEY (id),
	CONSTRAINT ck_promotions_name_valid CHECK (name = btrim(name) AND name <> ''),
	CONSTRAINT ck_promotions_type_allowed CHECK (promotion_type IN ('percentage', 'fixed_amount', 'buy_x_get_y')),
	CONSTRAINT ck_promotions_status_allowed CHECK (status IN ('draft', 'active', 'suspended', 'archived')),
	CONSTRAINT ck_promotions_archive_timestamp_matches CHECK ((status = 'archived') = (archived_at IS NOT NULL)),
	CONSTRAINT ck_promotions_schedule_valid CHECK (ends_at IS NULL OR ends_at > starts_at),
	CONSTRAINT ck_promotions_priority_bounded CHECK (priority BETWEEN -10000 AND 10000),
	CONSTRAINT ck_promotions_eligibility_mode_allowed CHECK (eligibility_mode IN ('store_wide', 'scoped')),
	CONSTRAINT ck_promotions_reward_scope_mode_allowed CHECK (reward_scope_mode IN ('qualifying', 'explicit')),
	CONSTRAINT ck_promotions_type_configuration_valid CHECK ((promotion_type = 'percentage' AND percentage_basis_points BETWEEN 1 AND 10000 AND fixed_amount_minor IS NULL AND buy_quantity IS NULL AND get_quantity IS NULL) OR (promotion_type = 'fixed_amount' AND percentage_basis_points IS NULL AND fixed_amount_minor > 0 AND buy_quantity IS NULL AND get_quantity IS NULL) OR (promotion_type = 'buy_x_get_y' AND percentage_basis_points IS NULL AND fixed_amount_minor IS NULL AND buy_quantity > 0 AND get_quantity > 0)),
	CONSTRAINT ck_promotions_reward_scope_only_for_buy_x_get_y CHECK (promotion_type = 'buy_x_get_y' OR reward_scope_mode = 'qualifying'),
	CONSTRAINT ck_promotions_minimum_quantity_positive CHECK (minimum_qualifying_quantity > 0),
	CONSTRAINT ck_promotions_minimum_subtotal_nonnegative CHECK (minimum_subtotal_minor >= 0),
	CONSTRAINT ck_promotions_maximum_units_positive CHECK (maximum_discounted_units IS NULL OR maximum_discounted_units > 0),
	CONSTRAINT ck_promotions_maximum_amount_positive CHECK (maximum_discount_amount_minor IS NULL OR maximum_discount_amount_minor > 0),
	CONSTRAINT ck_promotions_coupon_code_normalized CHECK (coupon_code IS NULL OR (coupon_code = upper(btrim(coupon_code)) AND coupon_code ~ '^[A-Z0-9][A-Z0-9_-]{2,63}$')),
	CONSTRAINT ck_promotions_version_positive CHECK (version > 0),
	CONSTRAINT ck_promotions_updated_after_created CHECK (updated_at >= created_at),
	CONSTRAINT ck_promotions_archived_after_created CHECK (archived_at IS NULL OR archived_at >= created_at),
	CONSTRAINT uq_promotions_store_id UNIQUE (store_id, id),
	CONSTRAINT fk_promotions_store FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotions_currency FOREIGN KEY(currency_code) REFERENCES currencies (code) ON DELETE RESTRICT,
	CONSTRAINT fk_promotions_created_by FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
);""",
    "CREATE INDEX ix_promotions_store_schedule ON promotions (store_id, starts_at, ends_at, id);",
    "CREATE INDEX ix_promotions_store_status_priority ON promotions (store_id, status, priority, id);",
    "CREATE UNIQUE INDEX uq_promotions_store_coupon_code ON promotions (store_id, coupon_code) WHERE coupon_code IS NOT NULL;",
    """CREATE TABLE promotion_scope_assignments (
	store_id UUID NOT NULL,
	promotion_id UUID NOT NULL,
	scope_role VARCHAR(16) NOT NULL,
	scope_type VARCHAR(16) NOT NULL,
	product_id UUID,
	variant_id UUID,
	category_id UUID,
	collection_id UUID,
	assigned_by_user_id UUID NOT NULL,
	assigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL,
	removed_by_user_id UUID,
	removed_at TIMESTAMP WITH TIME ZONE,
	id UUID DEFAULT uuidv7() NOT NULL,
	CONSTRAINT pk_promotion_scope_assignments PRIMARY KEY (id),
	CONSTRAINT ck_promotion_scope_assignments_role_allowed CHECK (scope_role IN ('qualifying', 'reward')),
	CONSTRAINT ck_promotion_scope_assignments_type_allowed CHECK (scope_type IN ('product', 'variant', 'category', 'collection')),
	CONSTRAINT ck_promotion_scope_assignments_target_shape_valid CHECK ((scope_type = 'product' AND product_id IS NOT NULL AND variant_id IS NULL AND category_id IS NULL AND collection_id IS NULL) OR (scope_type = 'variant' AND product_id IS NOT NULL AND variant_id IS NOT NULL AND category_id IS NULL AND collection_id IS NULL) OR (scope_type = 'category' AND product_id IS NULL AND variant_id IS NULL AND category_id IS NOT NULL AND collection_id IS NULL) OR (scope_type = 'collection' AND product_id IS NULL AND variant_id IS NULL AND category_id IS NULL AND collection_id IS NOT NULL)),
	CONSTRAINT ck_promotion_scope_assignments_removal_fields_match CHECK ((removed_at IS NULL) = (removed_by_user_id IS NULL)),
	CONSTRAINT ck_promotion_scope_assignments_removal_after_assignment CHECK (removed_at IS NULL OR removed_at >= assigned_at),
	CONSTRAINT fk_promotion_scopes_store_promotion FOREIGN KEY(store_id, promotion_id) REFERENCES promotions (store_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_store_product FOREIGN KEY(store_id, product_id) REFERENCES products (store_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_store_product_variant FOREIGN KEY(store_id, product_id, variant_id) REFERENCES product_variants (store_id, product_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_store_category FOREIGN KEY(store_id, category_id) REFERENCES categories (store_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_store_collection FOREIGN KEY(store_id, collection_id) REFERENCES collections (store_id, id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_store FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_assigned_by FOREIGN KEY(assigned_by_user_id) REFERENCES users (id) ON DELETE RESTRICT,
	CONSTRAINT fk_promotion_scopes_removed_by FOREIGN KEY(removed_by_user_id) REFERENCES users (id) ON DELETE RESTRICT
);""",
    "CREATE INDEX ix_promotion_scopes_current_promotion ON promotion_scope_assignments (store_id, promotion_id, scope_role, id) WHERE removed_at IS NULL;",
    "CREATE UNIQUE INDEX uq_promotion_scopes_current_category ON promotion_scope_assignments (store_id, promotion_id, scope_role, category_id) WHERE scope_type = 'category' AND removed_at IS NULL;",
    "CREATE UNIQUE INDEX uq_promotion_scopes_current_collection ON promotion_scope_assignments (store_id, promotion_id, scope_role, collection_id) WHERE scope_type = 'collection' AND removed_at IS NULL;",
    "CREATE UNIQUE INDEX uq_promotion_scopes_current_product ON promotion_scope_assignments (store_id, promotion_id, scope_role, product_id) WHERE scope_type = 'product' AND removed_at IS NULL;",
    "CREATE UNIQUE INDEX uq_promotion_scopes_current_variant ON promotion_scope_assignments (store_id, promotion_id, scope_role, variant_id) WHERE scope_type = 'variant' AND removed_at IS NULL;",
)

GUARDS = (
    """
    CREATE FUNCTION promotion_lifecycle_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF OLD.status = 'archived' AND NEW IS DISTINCT FROM OLD THEN
            RAISE EXCEPTION 'Archived promotions are immutable'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_promotions_archived_immutable';
        END IF;
        IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
            (OLD.status = 'draft' AND NEW.status IN ('active', 'archived')) OR
            (OLD.status = 'active' AND NEW.status IN ('suspended', 'archived')) OR
            (OLD.status = 'suspended' AND NEW.status IN ('active', 'archived'))
        ) THEN
            RAISE EXCEPTION 'Invalid promotion lifecycle transition'
                USING ERRCODE = '23514', CONSTRAINT = 'ck_promotions_lifecycle_transition';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_promotion_lifecycle_guard
    BEFORE UPDATE ON promotions
    FOR EACH ROW EXECUTE FUNCTION promotion_lifecycle_guard();
    """,
    """
    CREATE FUNCTION promotion_scope_history_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF OLD.removed_at IS NOT NULL OR
           NEW.store_id IS DISTINCT FROM OLD.store_id OR
           NEW.promotion_id IS DISTINCT FROM OLD.promotion_id OR
           NEW.scope_role IS DISTINCT FROM OLD.scope_role OR
           NEW.scope_type IS DISTINCT FROM OLD.scope_type OR
           NEW.product_id IS DISTINCT FROM OLD.product_id OR
           NEW.variant_id IS DISTINCT FROM OLD.variant_id OR
           NEW.category_id IS DISTINCT FROM OLD.category_id OR
           NEW.collection_id IS DISTINCT FROM OLD.collection_id OR
           NEW.assigned_by_user_id IS DISTINCT FROM OLD.assigned_by_user_id OR
           NEW.assigned_at IS DISTINCT FROM OLD.assigned_at OR
           NEW.id IS DISTINCT FROM OLD.id OR
           NEW.removed_at IS NULL OR NEW.removed_by_user_id IS NULL
        THEN
            RAISE EXCEPTION 'Promotion scope history is immutable'
                USING ERRCODE = '23514',
                      CONSTRAINT = 'ck_promotion_scope_assignments_history_immutable';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_promotion_scope_history_guard
    BEFORE UPDATE ON promotion_scope_assignments
    FOR EACH ROW EXECUTE FUNCTION promotion_scope_history_guard();
    """,
    """
    CREATE FUNCTION promotion_scope_overlap_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF EXISTS (
            SELECT 1 FROM public.promotion_scope_assignments AS existing
            WHERE existing.id <> NEW.id
              AND existing.store_id = NEW.store_id
              AND existing.promotion_id = NEW.promotion_id
              AND existing.scope_role = NEW.scope_role
              AND existing.scope_type = NEW.scope_type
              AND existing.product_id IS NOT DISTINCT FROM NEW.product_id
              AND existing.variant_id IS NOT DISTINCT FROM NEW.variant_id
              AND existing.category_id IS NOT DISTINCT FROM NEW.category_id
              AND existing.collection_id IS NOT DISTINCT FROM NEW.collection_id
              AND tstzrange(existing.assigned_at, existing.removed_at, '[)') &&
                  tstzrange(NEW.assigned_at, NEW.removed_at, '[)')
        ) THEN
            RAISE EXCEPTION 'Promotion scope assignment periods cannot overlap'
                USING ERRCODE = '23P01',
                      CONSTRAINT = 'ck_promotion_scope_assignments_periods_nonoverlapping';
        END IF;
        RETURN NEW;
    END;
    $$;
    """,
    """
    CREATE TRIGGER tr_promotion_scope_overlap_guard
    BEFORE INSERT OR UPDATE OF removed_at ON promotion_scope_assignments
    FOR EACH ROW EXECUTE FUNCTION promotion_scope_overlap_guard();
    """,
)


def upgrade() -> None:
    for statement in DDL:
        op.execute(sa.text(statement))
    for statement in GUARDS:
        op.execute(sa.text(statement))
    for function in (
        "promotion_lifecycle_guard",
        "promotion_scope_history_guard",
        "promotion_scope_overlap_guard",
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
            "GRANT UPDATE (name, description, status, starts_at, ends_at, priority, stackable, "
            "eligibility_mode, reward_scope_mode, coupon_code, minimum_qualifying_quantity, "
            "minimum_subtotal_minor, maximum_discounted_units, maximum_discount_amount_minor, "
            "version, updated_at, archived_at) ON TABLE promotions TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (removed_by_user_id, removed_at) "
            "ON TABLE promotion_scope_assignments TO commerce_runtime"
        )
    )


def downgrade() -> None:
    for table in reversed(TABLE_NAMES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_runtime"))
        op.execute(sa.text(f"DROP TABLE {table}"))
    for function in (
        "promotion_scope_overlap_guard",
        "promotion_scope_history_guard",
        "promotion_lifecycle_guard",
    ):
        op.execute(sa.text(f"DROP FUNCTION {function}()"))
