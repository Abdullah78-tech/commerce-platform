"""Expand authentication privileges and add shared login rate counters.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing installations must run infrastructure/postgres/20-auth-role.sql first.
    op.execute(
        sa.text("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'commerce_auth'
                AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
                AND NOT rolreplication AND NOT rolbypassrls) THEN
                RAISE EXCEPTION 'Provision compatible commerce_auth before migration 0008';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_catalog.pg_auth_members memberships
                JOIN pg_catalog.pg_roles roles ON roles.oid = memberships.member
                WHERE roles.rolname = 'commerce_auth'
            ) THEN
                RAISE EXCEPTION 'commerce_auth must not inherit another role';
            END IF;
            IF NOT pg_catalog.has_database_privilege(
                'commerce_auth', pg_catalog.current_database(), 'CONNECT'
            ) OR NOT pg_catalog.has_schema_privilege('commerce_auth', 'public', 'USAGE') THEN
                RAISE EXCEPTION 'Provision commerce_auth database and schema access first';
            END IF;
        END $$
    """)
    )
    op.create_table(
        "admin_login_rate_limits",
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "scope IN ('client_5m', 'client_1h', 'global_1m')",
            name="ck_admin_login_rate_limits_scope_allowed",
        ),
        sa.CheckConstraint(
            "key_hash ~ '^[0-9a-f]{64}$'", name="ck_admin_login_rate_limits_key_hash_format"
        ),
        sa.CheckConstraint(
            "attempt_count > 0", name="ck_admin_login_rate_limits_attempt_count_positive"
        ),
        sa.CheckConstraint(
            "expires_at > window_started_at", name="ck_admin_login_rate_limits_expiry_after_start"
        ),
        sa.PrimaryKeyConstraint("scope", "key_hash", name="pk_admin_login_rate_limits"),
    )
    op.create_index(
        "ix_admin_login_rate_limits_expires_at", "admin_login_rate_limits", ["expires_at"]
    )
    op.execute(sa.text("GRANT SELECT ON TABLE users, admin_credentials TO commerce_auth"))
    op.execute(
        sa.text(
            "GRANT UPDATE (password_hash, password_changed_at) "
            "ON TABLE admin_credentials TO commerce_auth"
        )
    )
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT ON TABLE admin_sessions, admin_login_throttles, "
            "admin_login_rate_limits TO commerce_auth"
        )
    )
    op.execute(
        sa.text("GRANT UPDATE (last_seen_at, revoked_at) ON TABLE admin_sessions TO commerce_auth")
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (failure_count, window_started_at, blocked_until, updated_at) "
            "ON TABLE admin_login_throttles TO commerce_auth"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (attempt_count, window_started_at, expires_at, updated_at) "
            "ON TABLE admin_login_rate_limits TO commerce_auth"
        )
    )
    op.execute(sa.text("GRANT INSERT ON TABLE audit_logs TO commerce_auth"))


def downgrade() -> None:
    for table in (
        "users",
        "admin_credentials",
        "admin_sessions",
        "admin_login_throttles",
        "admin_login_rate_limits",
        "audit_logs",
    ):
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table}" FROM commerce_auth'))
    op.drop_index("ix_admin_login_rate_limits_expires_at", table_name="admin_login_rate_limits")
    op.drop_table("admin_login_rate_limits")
