"""Add immutable storefront presentation drafts and published projection.

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "storefront_configuration_revisions",
    "storefront_configurations",
    "storefront_revision_references",
)
FUNCTIONS = (
    "guard_storefront_revision_history()",
    "guard_storefront_configuration_pointers()",
)


def upgrade() -> None:
    op.create_table(
        "storefront_configuration_revisions",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_number", sa.BigInteger(), nullable=False),
        sa.Column("branding", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("theme", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("navigation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("homepage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.CheckConstraint("revision_number > 0", name="revision_number_positive"),
        sa.CheckConstraint("jsonb_typeof(branding) = 'object'", name="branding_object"),
        sa.CheckConstraint("jsonb_typeof(theme) = 'object'", name="theme_object"),
        sa.CheckConstraint("jsonb_typeof(navigation) = 'object'", name="navigation_object"),
        sa.CheckConstraint("jsonb_typeof(homepage) = 'array'", name="homepage_array"),
        sa.CheckConstraint("octet_length(branding::text) <= 32768", name="branding_size_bounded"),
        sa.CheckConstraint("octet_length(theme::text) <= 16384", name="theme_size_bounded"),
        sa.CheckConstraint(
            "octet_length(navigation::text) <= 65536", name="navigation_size_bounded"
        ),
        sa.CheckConstraint("octet_length(homepage::text) <= 131072", name="homepage_size_bounded"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_storefront_revisions_created_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_storefront_revisions_store",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_storefront_configuration_revisions"),
        sa.UniqueConstraint("store_id", "id", name="uq_storefront_revisions_store_id_id"),
        sa.UniqueConstraint(
            "store_id",
            "revision_number",
            name="uq_storefront_revisions_store_revision_number",
        ),
    )
    op.create_index(
        "ix_storefront_revisions_store_created",
        "storefront_configuration_revisions",
        ["store_id", "created_at", "id"],
    )
    op.create_table(
        "storefront_configurations",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("draft_revision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("published_revision_id", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        sa.CheckConstraint(
            "(published_revision_id IS NULL) = (published_at IS NULL)",
            name="published_timestamp_matches",
        ),
        sa.CheckConstraint(
            "(published_revision_id IS NULL) = (published_by_user_id IS NULL)",
            name="published_actor_matches",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "draft_revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_config_draft_revision",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "published_revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_config_published_revision",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            name="fk_storefront_config_published_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_storefront_config_store",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("store_id", name="pk_storefront_configurations"),
    )
    op.create_table(
        "storefront_revision_references",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reference_path", sa.String(length=200), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("media_asset_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("collection_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "target_type IN ('media', 'product', 'category', 'collection')",
            name="target_type_allowed",
        ),
        sa.CheckConstraint(
            "reference_path = btrim(reference_path) AND reference_path <> '' "
            "AND length(reference_path) <= 200",
            name="reference_path_valid",
        ),
        sa.CheckConstraint(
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
        sa.ForeignKeyConstraint(
            ["store_id", "category_id"],
            ["categories.store_id", "categories.id"],
            name="fk_storefront_references_store_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "collection_id"],
            ["collections.store_id", "collections.id"],
            name="fk_storefront_references_store_collection",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "media_asset_id"],
            ["media_assets.store_id", "media_assets.id"],
            name="fk_storefront_references_store_media",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_storefront_references_store_product",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "revision_id"],
            [
                "storefront_configuration_revisions.store_id",
                "storefront_configuration_revisions.id",
            ],
            name="fk_storefront_references_store_revision",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_storefront_references_store",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_storefront_revision_references"),
        sa.UniqueConstraint(
            "store_id",
            "revision_id",
            "reference_path",
            name="uq_storefront_references_revision_path",
        ),
    )
    op.create_index(
        "ix_storefront_references_revision",
        "storefront_revision_references",
        ["store_id", "revision_id", "target_type", "id"],
    )
    op.execute(
        sa.text(
            """
            CREATE FUNCTION guard_storefront_revision_history() RETURNS trigger
            LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
            BEGIN
                RAISE EXCEPTION 'Storefront configuration history is immutable'
                    USING ERRCODE = '23514',
                          CONSTRAINT = 'ck_storefront_revision_history_immutable';
            END;
            $$
            """
        )
    )
    for table in ("storefront_configuration_revisions", "storefront_revision_references"):
        op.execute(
            sa.text(
                f"CREATE TRIGGER tr_{table}_immutable BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION guard_storefront_revision_history()"
            )
        )
    op.execute(
        sa.text(
            """
            CREATE FUNCTION guard_storefront_configuration_pointers() RETURNS trigger
            LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
            DECLARE
                old_draft_number bigint;
                new_draft_number bigint;
                old_published_number bigint;
                new_published_number bigint;
            BEGIN
                SELECT revision_number INTO old_draft_number
                FROM public.storefront_configuration_revisions
                WHERE store_id = OLD.store_id AND id = OLD.draft_revision_id;
                SELECT revision_number INTO new_draft_number
                FROM public.storefront_configuration_revisions
                WHERE store_id = NEW.store_id AND id = NEW.draft_revision_id;
                IF new_draft_number < old_draft_number THEN
                    RAISE EXCEPTION 'Draft configuration cannot move backwards'
                        USING ERRCODE = '23514',
                              CONSTRAINT = 'ck_storefront_config_draft_monotonic';
                END IF;
                IF OLD.published_revision_id IS NOT NULL THEN
                    SELECT revision_number INTO old_published_number
                    FROM public.storefront_configuration_revisions
                    WHERE store_id = OLD.store_id AND id = OLD.published_revision_id;
                    IF NEW.published_revision_id IS NULL THEN
                        RAISE EXCEPTION 'Published configuration cannot be removed'
                            USING ERRCODE = '23514',
                                  CONSTRAINT = 'ck_storefront_config_published_preserved';
                    END IF;
                    SELECT revision_number INTO new_published_number
                    FROM public.storefront_configuration_revisions
                    WHERE store_id = NEW.store_id AND id = NEW.published_revision_id;
                    IF new_published_number < old_published_number THEN
                        RAISE EXCEPTION 'Published configuration cannot move backwards'
                            USING ERRCODE = '23514',
                                  CONSTRAINT = 'ck_storefront_config_published_monotonic';
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE TRIGGER tr_storefront_config_pointers BEFORE UPDATE ON "
            "storefront_configurations FOR EACH ROW EXECUTE FUNCTION "
            "guard_storefront_configuration_pointers()"
        )
    )
    op.execute(
        sa.text(
            """
            CREATE VIEW storefront_published_configurations
            WITH (security_barrier = true) AS
            SELECT configuration.store_id,
                   configuration.published_at,
                   revision.branding,
                   revision.theme,
                   revision.navigation,
                   revision.homepage
            FROM storefront_configurations AS configuration
            JOIN storefront_configuration_revisions AS revision
              ON revision.store_id = configuration.store_id
             AND revision.id = configuration.published_revision_id
            WHERE configuration.published_revision_id IS NOT NULL
            """
        )
    )
    for function in FUNCTIONS:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON FUNCTION {function} FROM PUBLIC, commerce_runtime, "
                "commerce_auth, commerce_storefront, commerce_storefront_app"
            )
        )
    for table in TABLES:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC, commerce_auth, "
                "commerce_storefront, commerce_storefront_app"
            )
        )
    op.execute(
        sa.text(
            "REVOKE ALL PRIVILEGES ON TABLE storefront_published_configurations "
            "FROM PUBLIC, commerce_runtime, commerce_auth, commerce_storefront_app"
        )
    )
    op.execute(
        sa.text(
            "GRANT SELECT ON TABLE storefront_configuration_revisions, "
            "storefront_configurations, storefront_revision_references TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT INSERT (store_id, revision_number, branding, theme, navigation, homepage, "
            "created_by_user_id) ON TABLE storefront_configuration_revisions TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT INSERT (store_id, draft_revision_id, published_revision_id, "
            "published_at, published_by_user_id) ON TABLE storefront_configurations "
            "TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (draft_revision_id, published_revision_id, version, updated_at, "
            "published_at, published_by_user_id) ON TABLE storefront_configurations "
            "TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT INSERT (store_id, revision_id, reference_path, target_type, media_asset_id, "
            "product_id, category_id, collection_id) ON TABLE "
            "storefront_revision_references TO commerce_runtime"
        )
    )
    op.execute(
        sa.text("GRANT SELECT ON TABLE storefront_published_configurations TO commerce_storefront")
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "REVOKE SELECT ON TABLE storefront_published_configurations FROM commerce_storefront"
        )
    )
    op.execute(sa.text("DROP VIEW storefront_published_configurations"))
    for table in reversed(TABLES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_runtime"))
        op.drop_table(table)
    for function in reversed(FUNCTIONS):
        op.execute(sa.text(f"DROP FUNCTION {function}"))
