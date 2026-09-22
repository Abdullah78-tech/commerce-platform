"""Create administrator credentials, sessions, and login throttles.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUTHENTICATION_TABLES = (
    "admin_credentials",
    "admin_sessions",
    "admin_login_throttles",
)


def upgrade() -> None:
    op.create_table(
        "admin_credentials",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "password_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "password_hash = btrim(password_hash) AND password_hash <> ''",
            name="password_hash_nonempty",
        ),
        sa.CheckConstraint(
            "password_changed_at >= created_at",
            name="password_changed_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_admin_credentials_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_admin_credentials"),
    )

    op.create_table(
        "admin_sessions",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="token_hash_format"),
        sa.CheckConstraint("csrf_token_hash ~ '^[0-9a-f]{64}$'", name="csrf_token_hash_format"),
        sa.CheckConstraint("expires_at > created_at", name="expires_at_after_created_at"),
        sa.CheckConstraint("last_seen_at >= created_at", name="last_seen_at_not_before_created_at"),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="revoked_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_admin_sessions_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_admin_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_admin_sessions_token_hash"),
    )
    op.create_index("ix_admin_sessions_user_id", "admin_sessions", ["user_id"])
    op.create_index("ix_admin_sessions_expires_at", "admin_sessions", ["expires_at"])

    op.create_table(
        "admin_login_throttles",
        sa.Column("identifier_hash", sa.String(length=64), nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("identifier_hash ~ '^[0-9a-f]{64}$'", name="identifier_hash_format"),
        sa.CheckConstraint("failure_count >= 0", name="failure_count_nonnegative"),
        sa.CheckConstraint(
            "blocked_until IS NULL OR blocked_until >= window_started_at",
            name="blocked_until_not_before_window",
        ),
        sa.CheckConstraint("updated_at >= window_started_at", name="updated_at_not_before_window"),
        sa.PrimaryKeyConstraint("identifier_hash", name="pk_admin_login_throttles"),
    )

    for table_name in AUTHENTICATION_TABLES:
        op.execute(
            sa.text(f'GRANT SELECT, INSERT, UPDATE ON TABLE "{table_name}" TO commerce_runtime')
        )


def downgrade() -> None:
    for table_name in reversed(AUTHENTICATION_TABLES):
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table_name}" FROM commerce_runtime'))
    op.drop_table("admin_login_throttles")
    op.drop_table("admin_sessions")
    op.drop_table("admin_credentials")
