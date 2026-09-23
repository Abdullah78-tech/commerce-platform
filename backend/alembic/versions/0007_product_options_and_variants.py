"""Add selling units, product options, and draft variant identities.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.Column:
    return sa.Column(
        "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
    )


def _store_product() -> tuple[sa.Column, sa.Column]:
    return (
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
    )


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return (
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
    )


def _option_checks() -> tuple[sa.CheckConstraint, ...]:
    return (
        sa.CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'",
            name="code_normalized",
        ),
        sa.CheckConstraint(
            "display_name = btrim(display_name) AND display_name <> ''",
            name="display_name_nonempty",
        ),
        sa.CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint("status IN ('active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
    )


def upgrade() -> None:
    op.create_table(
        "selling_units",
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("dimension", sa.String(length=12), nullable=False),
        sa.Column("max_quantity_scale", sa.SmallInteger(), nullable=False),
        sa.Column("label_key", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z][a-z0-9_]*$'", name="code_normalized"
        ),
        sa.CheckConstraint("dimension IN ('count', 'length')", name="dimension_allowed"),
        sa.CheckConstraint("max_quantity_scale BETWEEN 0 AND 6", name="scale_allowed"),
        sa.CheckConstraint(
            "dimension <> 'count' OR max_quantity_scale = 0", name="count_scale_zero"
        ),
        sa.CheckConstraint(
            "label_key = btrim(label_key) AND label_key <> ''", name="label_key_nonempty"
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.PrimaryKeyConstraint("code", name="pk_selling_units"),
    )
    units = sa.table(
        "selling_units",
        sa.column("code", sa.String()),
        sa.column("dimension", sa.String()),
        sa.column("max_quantity_scale", sa.SmallInteger()),
        sa.column("label_key", sa.String()),
    )
    op.bulk_insert(
        units,
        [
            {
                "code": "item",
                "dimension": "count",
                "max_quantity_scale": 0,
                "label_key": "selling_unit.item",
            },
            {
                "code": "set",
                "dimension": "count",
                "max_quantity_scale": 0,
                "label_key": "selling_unit.set",
            },
            {
                "code": "meter",
                "dimension": "length",
                "max_quantity_scale": 6,
                "label_key": "selling_unit.meter",
            },
            {
                "code": "yard",
                "dimension": "length",
                "max_quantity_scale": 6,
                "label_key": "selling_unit.yard",
            },
        ],
    )

    op.create_table(
        "product_options",
        _id(),
        *_store_product(),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        *_timestamps(),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_option_checks(),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_options_store_product_products",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_options"),
        sa.UniqueConstraint(
            "store_id", "product_id", "id", name="uq_product_options_store_product_id"
        ),
        sa.UniqueConstraint(
            "store_id", "product_id", "code", name="uq_product_options_store_product_code"
        ),
    )
    op.create_index(
        "ix_product_options_product_sort",
        "product_options",
        ["store_id", "product_id", "sort_position", "id"],
    )

    op.create_table(
        "product_option_values",
        _id(),
        *_store_product(),
        sa.Column("option_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        *_timestamps(),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_option_checks(),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id", "option_id"],
            ["product_options.store_id", "product_options.product_id", "product_options.id"],
            name="fk_product_option_values_store_product_option",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_option_values"),
        sa.UniqueConstraint(
            "store_id", "product_id", "option_id", "id", name="uq_product_option_values_scope_id"
        ),
        sa.UniqueConstraint(
            "store_id",
            "product_id",
            "option_id",
            "code",
            name="uq_product_option_values_scope_code",
        ),
    )
    op.create_index(
        "ix_product_option_values_option_sort",
        "product_option_values",
        ["store_id", "product_id", "option_id", "sort_position", "id"],
    )

    op.create_table(
        "product_variants",
        _id(),
        *_store_product(),
        sa.Column("combination_key", sa.Text(), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("barcode", sa.String(length=64), nullable=True),
        sa.Column("barcode_type", sa.String(length=16), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "selling_unit_code",
            sa.String(length=32),
            server_default=sa.text("'item'"),
            nullable=False,
        ),
        sa.Column(
            "minimum_quantity", sa.Numeric(18, 6), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("quantity_step", sa.Numeric(18, 6), server_default=sa.text("1"), nullable=False),
        sa.Column("quantity_scale", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        *_timestamps(),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint(
            "sku IS NULL OR (sku = upper(btrim(sku)) AND sku ~ '^[A-Z0-9][A-Z0-9._/-]*$')",
            name="sku_normalized",
        ),
        sa.CheckConstraint(
            "(barcode IS NULL) = (barcode_type IS NULL)", name="barcode_fields_match"
        ),
        sa.CheckConstraint(
            "barcode_type IS NULL OR barcode_type IN ('gtin', 'custom')",
            name="barcode_type_allowed",
        ),
        sa.CheckConstraint(
            "barcode IS NULL OR (barcode = btrim(barcode) AND barcode <> '')",
            name="barcode_normalized",
        ),
        sa.CheckConstraint(
            "barcode_type <> 'gtin' OR (barcode ~ '^[0-9]+$' "
            "AND length(barcode) IN (8, 12, 13, 14))",
            name="gtin_shape",
        ),
        sa.CheckConstraint(
            "barcode_type <> 'custom' OR barcode ~ '^[A-Z0-9][A-Z0-9._/-]*$'",
            name="custom_barcode_shape",
        ),
        sa.CheckConstraint(
            "minimum_quantity > 0 AND quantity_step > 0", name="quantities_positive"
        ),
        sa.CheckConstraint("quantity_scale BETWEEN 0 AND 6", name="quantity_scale_allowed"),
        sa.CheckConstraint(
            "selling_unit_code NOT IN ('item', 'set') OR quantity_scale = 0",
            name="count_scale_zero",
        ),
        sa.CheckConstraint(
            "minimum_quantity = round(minimum_quantity, quantity_scale) "
            "AND quantity_step = round(quantity_step, quantity_scale)",
            name="quantities_fit_scale",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        sa.CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_variants_store_product_products",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["selling_unit_code"],
            ["selling_units.code"],
            name="fk_product_variants_selling_unit",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_variants"),
        sa.UniqueConstraint(
            "store_id", "product_id", "id", name="uq_product_variants_store_product_id"
        ),
    )
    op.create_index(
        "uq_product_variants_current_combination",
        "product_variants",
        ["store_id", "product_id", "combination_key"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft', 'active') AND deleted_at IS NULL"),
    )
    op.create_index(
        "uq_product_variants_store_sku",
        "product_variants",
        ["store_id", "sku"],
        unique=True,
        postgresql_where=sa.text("sku IS NOT NULL"),
    )
    op.create_index(
        "uq_product_variants_store_barcode",
        "product_variants",
        ["store_id", "barcode"],
        unique=True,
        postgresql_where=sa.text("barcode IS NOT NULL"),
    )
    op.create_index(
        "ix_product_variants_store_status_id", "product_variants", ["store_id", "status", "id"]
    )
    op.create_index(
        "ix_product_variants_product_status_id",
        "product_variants",
        ["store_id", "product_id", "status", "id"],
    )

    op.create_table(
        "product_variant_values",
        *_store_product(),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("option_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("value_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_product_variant_values_scope_variant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id", "option_id", "value_id"],
            [
                "product_option_values.store_id",
                "product_option_values.product_id",
                "product_option_values.option_id",
                "product_option_values.id",
            ],
            name="fk_product_variant_values_scope_value",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "store_id", "product_id", "variant_id", "option_id", name="pk_product_variant_values"
        ),
    )
    op.create_index(
        "ix_product_variant_values_value_variant",
        "product_variant_values",
        ["store_id", "product_id", "value_id", "variant_id"],
    )

    op.execute(
        sa.text("""
        CREATE FUNCTION validate_product_variant_combination(
            target_store uuid, target_product uuid, target_variant uuid
        ) RETURNS void LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
        DECLARE
            stored_key text;
            variant_status text;
            variant_deleted_at timestamptz;
            actual_key text;
            selected_count bigint;
            active_option_count bigint;
            invalid_count bigint;
        BEGIN
            SELECT combination_key, status, deleted_at
              INTO stored_key, variant_status, variant_deleted_at
              FROM public.product_variants
             WHERE store_id = target_store AND product_id = target_product AND id = target_variant;
            IF NOT FOUND THEN RETURN; END IF;
            SELECT coalesce(string_agg(s.option_id::text || '=' || s.value_id::text,
                                       ',' ORDER BY s.option_id), ''), count(*),
                   count(*) FILTER (WHERE o.status <> 'active' OR v.status <> 'active')
              INTO actual_key, selected_count, invalid_count
              FROM public.product_variant_values s
              JOIN public.product_options o ON (o.store_id, o.product_id, o.id) =
                                               (s.store_id, s.product_id, s.option_id)
              JOIN public.product_option_values v
                ON (v.store_id, v.product_id, v.option_id, v.id) =
                   (s.store_id, s.product_id, s.option_id, s.value_id)
             WHERE s.store_id = target_store AND s.product_id = target_product
               AND s.variant_id = target_variant;
            IF stored_key <> actual_key THEN
                RAISE EXCEPTION 'Variant combination key does not match selections'
                    USING ERRCODE = '23514';
            END IF;
            IF variant_status IN ('draft', 'active') AND variant_deleted_at IS NULL THEN
                SELECT count(*) INTO active_option_count FROM public.product_options
                 WHERE store_id = target_store AND product_id = target_product
                   AND status = 'active';
                IF selected_count <> active_option_count OR invalid_count <> 0 THEN
                    RAISE EXCEPTION 'Variant must select one active value for each active option'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION validate_product_variant_combination_trigger()
        RETURNS trigger LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
        BEGIN
            IF TG_TABLE_NAME = 'product_variants' THEN
                PERFORM public.validate_product_variant_combination(
                    NEW.store_id, NEW.product_id, NEW.id);
            ELSIF TG_OP = 'DELETE' THEN
                PERFORM public.validate_product_variant_combination(
                    OLD.store_id, OLD.product_id, OLD.variant_id);
            ELSE
                PERFORM public.validate_product_variant_combination(
                    NEW.store_id, NEW.product_id, NEW.variant_id);
            END IF;
            RETURN NULL;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE CONSTRAINT TRIGGER product_variant_combination_check
        AFTER INSERT OR UPDATE ON product_variants DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION validate_product_variant_combination_trigger()
    """)
    )
    op.execute(
        sa.text("""
        CREATE CONSTRAINT TRIGGER product_variant_selection_check
        AFTER INSERT OR UPDATE OR DELETE ON product_variant_values DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION validate_product_variant_combination_trigger()
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_product_option_topology()
        RETURNS trigger LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF OLD.status = 'archived' AND NEW.status <> 'archived' THEN
                    RAISE EXCEPTION 'Archived options and values cannot be reactivated'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            IF TG_TABLE_NAME = 'product_options' THEN
                IF NEW.status = 'active' AND TG_OP = 'INSERT'
                   AND EXISTS (SELECT 1 FROM public.product_variants
                                WHERE store_id = NEW.store_id AND product_id = NEW.product_id
                                  AND status IN ('draft', 'active')
                                  AND deleted_at IS NULL) THEN
                    RAISE EXCEPTION 'Archive current variants before adding an option'
                        USING ERRCODE = '23514';
                END IF;
                IF TG_OP = 'UPDATE' AND NEW.status = 'archived' AND OLD.status = 'active'
                   AND EXISTS (SELECT 1 FROM public.product_variant_values s
                               JOIN public.product_variants v
                                 ON (v.store_id, v.product_id, v.id) =
                                    (s.store_id, s.product_id, s.variant_id)
                               WHERE s.store_id = NEW.store_id AND s.product_id = NEW.product_id
                                 AND s.option_id = NEW.id AND v.status IN ('draft', 'active')
                                 AND v.deleted_at IS NULL) THEN
                    RAISE EXCEPTION 'Archive referencing variants before archiving the option'
                        USING ERRCODE = '23514';
                END IF;
            ELSIF TG_OP = 'UPDATE' AND NEW.status = 'archived' AND OLD.status = 'active'
                  AND EXISTS (SELECT 1 FROM public.product_variant_values s
                              JOIN public.product_variants v
                                ON (v.store_id, v.product_id, v.id) =
                                   (s.store_id, s.product_id, s.variant_id)
                              WHERE s.store_id = NEW.store_id AND s.product_id = NEW.product_id
                                AND s.option_id = NEW.option_id AND s.value_id = NEW.id
                                AND v.status IN ('draft', 'active') AND v.deleted_at IS NULL) THEN
                RAISE EXCEPTION 'Archive referencing variants before archiving the value'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE TRIGGER product_option_topology_guard
        BEFORE INSERT OR UPDATE OF status ON product_options
        FOR EACH ROW EXECUTE FUNCTION guard_product_option_topology()
    """)
    )
    op.execute(
        sa.text("""
        CREATE TRIGGER product_option_value_topology_guard
        BEFORE UPDATE OF status ON product_option_values
        FOR EACH ROW EXECUTE FUNCTION guard_product_option_topology()
    """)
    )
    op.execute(
        sa.text("""
        CREATE FUNCTION guard_product_variant_lifecycle()
        RETURNS trigger LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
        BEGIN
            IF OLD.status = 'archived' AND NEW.status <> 'archived' THEN
                RAISE EXCEPTION 'Archived variants cannot be reactivated'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END $$
    """)
    )
    op.execute(
        sa.text("""
        CREATE TRIGGER product_variant_lifecycle_guard
        BEFORE UPDATE OF status ON product_variants
        FOR EACH ROW EXECUTE FUNCTION guard_product_variant_lifecycle()
    """)
    )

    op.execute(sa.text("GRANT SELECT ON TABLE selling_units TO commerce_runtime"))
    for table_name in ("product_options", "product_option_values"):
        op.execute(sa.text(f'GRANT SELECT, INSERT ON TABLE "{table_name}" TO commerce_runtime'))
        op.execute(
            sa.text(
                f"GRANT UPDATE (display_name, sort_position, status, version, updated_at, "
                f'archived_at) ON TABLE "{table_name}" TO commerce_runtime'
            )
        )
    op.execute(sa.text("GRANT SELECT, INSERT ON TABLE product_variants TO commerce_runtime"))
    op.execute(
        sa.text("""
        GRANT UPDATE (sku, barcode, barcode_type, status, version, selling_unit_code,
                      minimum_quantity, quantity_step, quantity_scale, updated_at,
                      archived_at) ON TABLE product_variants TO commerce_runtime
    """)
    )
    op.execute(sa.text("GRANT SELECT, INSERT ON TABLE product_variant_values TO commerce_runtime"))


def downgrade() -> None:
    for table_name in (
        "product_variant_values",
        "product_variants",
        "product_option_values",
        "product_options",
        "selling_units",
    ):
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table_name}" FROM commerce_runtime'))
    op.drop_table("product_variant_values")
    op.drop_table("product_variants")
    op.drop_table("product_option_values")
    op.drop_table("product_options")
    op.drop_table("selling_units")
    op.execute(sa.text("DROP FUNCTION guard_product_option_topology()"))
    op.execute(sa.text("DROP FUNCTION guard_product_variant_lifecycle()"))
    op.execute(sa.text("DROP FUNCTION validate_product_variant_combination_trigger()"))
    op.execute(sa.text("DROP FUNCTION validate_product_variant_combination(uuid, uuid, uuid)"))
