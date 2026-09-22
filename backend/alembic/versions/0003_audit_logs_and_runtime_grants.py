"""Create audit logs and grant runtime access.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MUTABLE_TABLES = (
    "stores",
    "store_domains",
    "users",
    "platform_role_assignments",
    "store_memberships",
)


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("authorization_scope", sa.String(length=20), nullable=False),
        sa.CheckConstraint(
            "authorization_scope IN ('platform', 'store', 'system')",
            name="authorization_scope_allowed",
        ),
        sa.CheckConstraint(
            "authorization_scope <> 'store' OR store_id IS NOT NULL",
            name="store_scope_requires_store",
        ),
        sa.CheckConstraint(
            "authorization_scope = 'system' OR actor_user_id IS NOT NULL",
            name="user_scope_requires_actor",
        ),
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("subject_type", sa.String(length=100), nullable=False),
        sa.Column("subject_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("action = btrim(action) AND action <> ''", name="action_nonempty"),
        sa.CheckConstraint(
            "subject_type = btrim(subject_type) AND subject_type <> ''",
            name="subject_type_nonempty",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name="fk_audit_logs_actor_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"], ["stores.id"], name="fk_audit_logs_store_id_stores", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_logs"),
    )
    op.create_index("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    op.create_index("ix_audit_logs_store_id_occurred_at", "audit_logs", ["store_id", "occurred_at"])
    op.create_index("ix_audit_logs_subject", "audit_logs", ["subject_type", "subject_id"])

    for table_name in MUTABLE_TABLES:
        op.execute(
            sa.text(f'GRANT SELECT, INSERT, UPDATE ON TABLE "{table_name}" TO commerce_runtime')
        )
    op.execute(sa.text("GRANT SELECT, INSERT ON TABLE audit_logs TO commerce_runtime"))


def downgrade() -> None:
    op.execute(sa.text("REVOKE ALL PRIVILEGES ON TABLE audit_logs FROM commerce_runtime"))
    for table_name in MUTABLE_TABLES:
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table_name}" FROM commerce_runtime'))
    op.drop_table("audit_logs")
