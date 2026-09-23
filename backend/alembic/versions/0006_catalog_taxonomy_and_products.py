"""Create catalog taxonomy and basic products.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CATALOG_TABLES = (
    "categories",
    "collections",
    "products",
    "product_category_assignments",
    "product_collection_assignments",
)


def _uuid_primary_key() -> sa.Column:
    return sa.Column(
        "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
    )


def _store_id() -> sa.Column:
    return sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False)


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


def upgrade() -> None:
    op.create_table(
        "categories",
        _uuid_primary_key(),
        _store_id(),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        *_timestamps(),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        sa.CheckConstraint("slug = lower(btrim(slug)) AND slug <> ''", name="slug_normalized"),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'", name="slug_format"),
        sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name="status_matches_archived_at",
        ),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_self_parent"),
        sa.CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        sa.CheckConstraint("version > 0", name="version_positive"),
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
            ["store_id"], ["stores.id"], name="fk_categories_store_id_stores", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_categories"),
        sa.UniqueConstraint("store_id", "id", name="uq_categories_store_id_id"),
        sa.UniqueConstraint("store_id", "slug", name="uq_categories_store_id_slug"),
    )
    op.create_foreign_key(
        "fk_categories_store_id_parent_id_categories",
        "categories",
        "categories",
        ["store_id", "parent_id"],
        ["store_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_categories_store_parent_sort",
        "categories",
        ["store_id", "parent_id", "sort_position", "id"],
    )
    op.create_index(
        "ix_categories_store_status_sort",
        "categories",
        ["store_id", "status", "sort_position", "id"],
    )

    op.create_table(
        "collections",
        _uuid_primary_key(),
        _store_id(),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        *_timestamps(),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        sa.CheckConstraint("slug = lower(btrim(slug)) AND slug <> ''", name="slug_normalized"),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'", name="slug_format"),
        sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name="status_matches_archived_at",
        ),
        sa.CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        sa.CheckConstraint("version > 0", name="version_positive"),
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
            ["store_id"], ["stores.id"], name="fk_collections_store_id_stores", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collections"),
        sa.UniqueConstraint("store_id", "id", name="uq_collections_store_id_id"),
        sa.UniqueConstraint("store_id", "slug", name="uq_collections_store_id_slug"),
    )
    op.create_index(
        "ix_collections_store_status_sort",
        "collections",
        ["store_id", "status", "sort_position", "id"],
    )

    op.create_table(
        "products",
        _uuid_primary_key(),
        _store_id(),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("short_description", sa.String(length=500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        *_timestamps(),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        sa.CheckConstraint("slug = lower(btrim(slug)) AND slug <> ''", name="slug_normalized"),
        sa.CheckConstraint("slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'", name="slug_format"),
        sa.CheckConstraint("status IN ('draft', 'active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "status <> 'draft' OR published_at IS NULL", name="draft_is_unpublished"
        ),
        sa.CheckConstraint(
            "status <> 'active' OR (published_at IS NOT NULL AND archived_at IS NULL)",
            name="active_is_published",
        ),
        sa.CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name="status_matches_archived_at",
        ),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.CheckConstraint(
            "published_at IS NULL OR published_at >= created_at",
            name="published_at_not_before_created_at",
        ),
        sa.CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        sa.CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"], ["stores.id"], name="fk_products_store_id_stores", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_products"),
        sa.UniqueConstraint("store_id", "id", name="uq_products_store_id_id"),
        sa.UniqueConstraint("store_id", "slug", name="uq_products_store_id_slug"),
    )
    op.create_index("ix_products_store_status_id", "products", ["store_id", "status", "id"])
    op.create_index("ix_products_store_name_id", "products", ["store_id", "name", "id"])

    op.create_table(
        "product_category_assignments",
        _uuid_primary_key(),
        _store_id(),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("assigned_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("removed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        sa.CheckConstraint(
            "(removed_at IS NULL) = (removed_by_user_id IS NULL)",
            name="removal_fields_match",
        ),
        sa.CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at",
            name="removed_at_not_before_assigned_at",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name="fk_product_category_assignments_assigned_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["removed_by_user_id"],
            ["users.id"],
            name="fk_product_category_assignments_removed_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_product_category_assignments_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_category_assignments_store_product_products",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "category_id"],
            ["categories.store_id", "categories.id"],
            name="fk_product_category_assignments_store_category_categories",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_category_assignments"),
    )
    op.create_index(
        "uq_product_category_assignments_current",
        "product_category_assignments",
        ["store_id", "product_id", "category_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_product_category_assignments_product_sort",
        "product_category_assignments",
        ["store_id", "product_id", "sort_position", "category_id", "id"],
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_product_category_assignments_category_sort",
        "product_category_assignments",
        ["store_id", "category_id", "sort_position", "product_id", "id"],
        postgresql_where=sa.text("removed_at IS NULL"),
    )

    op.create_table(
        "product_collection_assignments",
        _uuid_primary_key(),
        _store_id(),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("collection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sort_position", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("assigned_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("removed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        sa.CheckConstraint(
            "(removed_at IS NULL) = (removed_by_user_id IS NULL)",
            name="removal_fields_match",
        ),
        sa.CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at",
            name="removed_at_not_before_assigned_at",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name="fk_product_collection_assignments_assigned_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["removed_by_user_id"],
            ["users.id"],
            name="fk_product_collection_assignments_removed_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_product_collection_assignments_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_collection_assignments_store_product_products",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "collection_id"],
            ["collections.store_id", "collections.id"],
            name="fk_product_collection_assignments_store_collection_collections",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_collection_assignments"),
    )
    op.create_index(
        "uq_product_collection_assignments_current",
        "product_collection_assignments",
        ["store_id", "product_id", "collection_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_product_collection_assignments_product_sort",
        "product_collection_assignments",
        ["store_id", "product_id", "sort_position", "collection_id", "id"],
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "ix_product_collection_assignments_collection_sort",
        "product_collection_assignments",
        ["store_id", "collection_id", "sort_position", "product_id", "id"],
        postgresql_where=sa.text("removed_at IS NULL"),
    )

    for table_name in CATALOG_TABLES:
        op.execute(
            sa.text(f'GRANT SELECT, INSERT, UPDATE ON TABLE "{table_name}" TO commerce_runtime')
        )


def downgrade() -> None:
    for table_name in reversed(CATALOG_TABLES):
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table_name}" FROM commerce_runtime'))
    op.drop_table("product_collection_assignments")
    op.drop_table("product_category_assignments")
    op.drop_table("products")
    op.drop_table("collections")
    op.drop_table("categories")
