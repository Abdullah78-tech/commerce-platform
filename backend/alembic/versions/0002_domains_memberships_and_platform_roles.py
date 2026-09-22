"""Create domains, memberships, and platform role assignments.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "store_domains",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hostname", sa.String(length=253), nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "hostname = lower(btrim(hostname)) AND hostname <> ''",
            name="hostname_normalized",
        ),
        sa.CheckConstraint(
            "hostname ~ '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+"
            "[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$'",
            name="hostname_format",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.CheckConstraint(
            "verified_at IS NULL OR verified_at >= created_at",
            name="verified_at_not_before_created_at",
        ),
        sa.CheckConstraint(
            "deleted_at IS NULL OR deleted_at >= created_at",
            name="deleted_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_store_domains_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_store_domains"),
        sa.UniqueConstraint("hostname", name="uq_store_domains_hostname"),
    )
    op.create_index("ix_store_domains_store_id", "store_domains", ["store_id"])
    op.create_index(
        "uq_store_domains_one_current_primary_per_store",
        "store_domains",
        ["store_id"],
        unique=True,
        postgresql_where=sa.text("is_primary AND deleted_at IS NULL"),
    )

    op.create_table(
        "platform_role_assignments",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("assigned_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint("role = 'platform_super_admin'", name="role_allowed"),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= assigned_at",
            name="revoked_at_not_before_assigned_at",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_by_user_id IS NOT NULL",
            name="revocation_actor_required",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name="fk_platform_role_assignments_assigned_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            name="fk_platform_role_assignments_revoked_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_platform_role_assignments_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_platform_role_assignments"),
    )
    op.create_index(
        "ix_platform_role_assignments_user_id", "platform_role_assignments", ["user_id"]
    )
    op.create_index(
        "uq_platform_role_assignments_one_current_super_admin",
        "platform_role_assignments",
        ["role"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    op.create_table(
        "store_memberships",
        sa.CheckConstraint(
            "(status = 'revoked') = (revoked_at IS NOT NULL)",
            name="status_matches_revocation",
        ),
        sa.CheckConstraint(
            "revoked_at IS NOT NULL OR revoked_by_user_id IS NULL",
            name="current_membership_has_no_revocation_actor",
        ),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.CheckConstraint("status IN ('active', 'suspended', 'revoked')", name="status_allowed"),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("assigned_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('store_owner', 'store_admin', 'product_manager', 'order_manager', "
            "'inventory_manager', 'viewer')",
            name="role_allowed",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= assigned_at",
            name="revoked_at_not_before_assigned_at",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_by_user_id IS NOT NULL",
            name="revocation_actor_required",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name="fk_store_memberships_assigned_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            name="fk_store_memberships_revoked_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_store_memberships_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_store_memberships_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_store_memberships"),
    )
    op.create_index("ix_store_memberships_store_id", "store_memberships", ["store_id"])
    op.create_index("ix_store_memberships_user_id", "store_memberships", ["user_id"])
    op.create_index(
        "uq_store_memberships_one_current_per_user_store",
        "store_memberships",
        ["store_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        "uq_store_memberships_one_current_owner_per_store",
        "store_memberships",
        ["store_id"],
        unique=True,
        postgresql_where=sa.text("role = 'store_owner' AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("store_memberships")
    op.drop_table("platform_role_assignments")
    op.drop_table("store_domains")
