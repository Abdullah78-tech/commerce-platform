"""Contract obsolete runtime authentication privileges.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_roles
                WHERE rolname = 'commerce_auth'
                  AND rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
                  AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls
            ) THEN
                RAISE EXCEPTION
                    'commerce_auth role is missing or incompatible for migration 0009';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_catalog.pg_auth_members memberships
                JOIN pg_catalog.pg_roles roles ON roles.oid = memberships.member
                WHERE roles.rolname = 'commerce_auth'
            ) THEN
                RAISE EXCEPTION 'commerce_auth must not inherit another role for migration 0009';
            END IF;
            IF NOT pg_catalog.has_database_privilege(
                'commerce_auth', pg_catalog.current_database(), 'CONNECT'
            ) OR pg_catalog.has_database_privilege(
                'commerce_auth', pg_catalog.current_database(), 'TEMP'
            ) OR NOT pg_catalog.has_schema_privilege('commerce_auth', 'public', 'USAGE')
              OR pg_catalog.has_schema_privilege('commerce_auth', 'public', 'CREATE') THEN
                RAISE EXCEPTION
                    'commerce_auth database/schema access is incompatible for migration 0009';
            END IF;
            IF EXISTS (
                SELECT 1 FROM pg_catalog.pg_class relations
                JOIN pg_catalog.pg_namespace namespaces
                  ON namespaces.oid = relations.relnamespace
                WHERE namespaces.nspname = 'public'
                  AND relations.relowner = 'commerce_auth'::pg_catalog.regrole
            ) OR EXISTS (
                SELECT 1 FROM pg_catalog.pg_namespace
                WHERE nspowner = 'commerce_auth'::pg_catalog.regrole
            ) OR EXISTS (
                SELECT 1 FROM pg_catalog.pg_database
                WHERE datdba = 'commerce_auth'::pg_catalog.regrole
                  AND datname = pg_catalog.current_database()
            ) THEN
                RAISE EXCEPTION 'commerce_auth must not own database objects for migration 0009';
            END IF;

            IF EXISTS (
                WITH expected(table_name, privilege_type) AS (
                    VALUES
                        ('users', 'SELECT'),
                        ('admin_credentials', 'SELECT'),
                        ('admin_sessions', 'SELECT'),
                        ('admin_sessions', 'INSERT'),
                        ('admin_login_throttles', 'SELECT'),
                        ('admin_login_throttles', 'INSERT'),
                        ('admin_login_rate_limits', 'SELECT'),
                        ('admin_login_rate_limits', 'INSERT'),
                        ('audit_logs', 'INSERT')
                ), actual AS (
                    SELECT table_name::text, privilege_type::text
                    FROM information_schema.role_table_grants
                    WHERE grantee = 'commerce_auth' AND table_schema = 'public'
                )
                (SELECT * FROM expected EXCEPT SELECT * FROM actual)
                UNION ALL
                (SELECT * FROM actual EXCEPT SELECT * FROM expected)
            ) THEN
                RAISE EXCEPTION
                    'commerce_auth table privileges do not exactly match migration 0008';
            END IF;

            IF EXISTS (
                WITH expected_tables(table_name, privilege_type) AS (
                    VALUES
                        ('users', 'SELECT'),
                        ('admin_credentials', 'SELECT'),
                        ('admin_sessions', 'SELECT'),
                        ('admin_sessions', 'INSERT'),
                        ('admin_login_throttles', 'SELECT'),
                        ('admin_login_throttles', 'INSERT'),
                        ('admin_login_rate_limits', 'SELECT'),
                        ('admin_login_rate_limits', 'INSERT'),
                        ('audit_logs', 'INSERT')
                ), expected_updates(table_name, column_name) AS (
                    VALUES
                        ('admin_credentials', 'password_hash'),
                        ('admin_credentials', 'password_changed_at'),
                        ('admin_sessions', 'last_seen_at'),
                        ('admin_sessions', 'revoked_at'),
                        ('admin_login_throttles', 'failure_count'),
                        ('admin_login_throttles', 'window_started_at'),
                        ('admin_login_throttles', 'blocked_until'),
                        ('admin_login_throttles', 'updated_at'),
                        ('admin_login_rate_limits', 'attempt_count'),
                        ('admin_login_rate_limits', 'window_started_at'),
                        ('admin_login_rate_limits', 'expires_at'),
                        ('admin_login_rate_limits', 'updated_at')
                ), expected AS (
                    SELECT tables.table_name, columns.column_name, tables.privilege_type
                    FROM expected_tables tables
                    JOIN information_schema.columns columns
                      ON columns.table_schema = 'public'
                     AND columns.table_name = tables.table_name
                    UNION
                    SELECT table_name, column_name, 'UPDATE' FROM expected_updates
                ), actual AS (
                    SELECT table_name::text, column_name::text, privilege_type::text
                    FROM information_schema.column_privileges
                    WHERE grantee = 'commerce_auth' AND table_schema = 'public'
                )
                (SELECT * FROM expected EXCEPT SELECT * FROM actual)
                UNION ALL
                (SELECT * FROM actual EXCEPT SELECT * FROM expected)
            ) THEN
                RAISE EXCEPTION
                    'commerce_auth column privileges do not exactly match migration 0008';
            END IF;

            IF EXISTS (
                WITH expected(table_name, privilege_type) AS (
                    VALUES
                        ('users', 'SELECT'),
                        ('admin_credentials', 'SELECT'),
                        ('admin_sessions', 'SELECT'),
                        ('admin_sessions', 'INSERT'),
                        ('admin_login_throttles', 'SELECT'),
                        ('admin_login_throttles', 'INSERT'),
                        ('admin_login_rate_limits', 'SELECT'),
                        ('admin_login_rate_limits', 'INSERT'),
                        ('audit_logs', 'INSERT')
                )
                SELECT 1
                FROM pg_catalog.pg_tables tables
                CROSS JOIN (
                    VALUES ('SELECT'), ('INSERT'), ('DELETE'), ('TRUNCATE'),
                           ('REFERENCES'), ('TRIGGER')
                ) privileges(privilege_type)
                WHERE tables.schemaname = 'public'
                  AND pg_catalog.has_table_privilege(
                      'commerce_auth', tables.tablename, privileges.privilege_type
                  ) <> EXISTS (
                      SELECT 1 FROM expected
                      WHERE expected.table_name = tables.tablename
                        AND expected.privilege_type = privileges.privilege_type
                  )
            ) THEN
                RAISE EXCEPTION
                    'commerce_auth effective table privileges are incompatible for migration 0009';
            END IF;

            IF EXISTS (
                WITH expected(table_name, column_name) AS (
                    VALUES
                        ('admin_credentials', 'password_hash'),
                        ('admin_credentials', 'password_changed_at'),
                        ('admin_sessions', 'last_seen_at'),
                        ('admin_sessions', 'revoked_at'),
                        ('admin_login_throttles', 'failure_count'),
                        ('admin_login_throttles', 'window_started_at'),
                        ('admin_login_throttles', 'blocked_until'),
                        ('admin_login_throttles', 'updated_at'),
                        ('admin_login_rate_limits', 'attempt_count'),
                        ('admin_login_rate_limits', 'window_started_at'),
                        ('admin_login_rate_limits', 'expires_at'),
                        ('admin_login_rate_limits', 'updated_at')
                )
                SELECT 1
                FROM information_schema.columns columns
                WHERE columns.table_schema = 'public'
                  AND pg_catalog.has_column_privilege(
                      'commerce_auth', columns.table_name, columns.column_name, 'UPDATE'
                  ) <> EXISTS (
                      SELECT 1 FROM expected
                      WHERE expected.table_name = columns.table_name
                        AND expected.column_name = columns.column_name
                  )
            ) THEN
                RAISE EXCEPTION
                    'commerce_auth effective UPDATE privileges are incompatible for migration 0009';
            END IF;

            IF EXISTS (
                WITH expected(table_name, privilege_type) AS (
                    VALUES
                        ('admin_credentials', 'SELECT'),
                        ('admin_credentials', 'INSERT'),
                        ('admin_credentials', 'UPDATE'),
                        ('admin_sessions', 'SELECT'),
                        ('admin_sessions', 'INSERT'),
                        ('admin_sessions', 'UPDATE'),
                        ('admin_login_throttles', 'SELECT'),
                        ('admin_login_throttles', 'INSERT'),
                        ('admin_login_throttles', 'UPDATE')
                ), actual AS (
                    SELECT table_name::text, privilege_type::text
                    FROM information_schema.role_table_grants
                    WHERE grantee = 'commerce_runtime'
                      AND table_schema = 'public'
                      AND table_name IN (
                          'admin_credentials', 'admin_sessions',
                          'admin_login_throttles', 'admin_login_rate_limits'
                      )
                )
                (SELECT * FROM expected EXCEPT SELECT * FROM actual)
                UNION ALL
                (SELECT * FROM actual EXCEPT SELECT * FROM expected)
            ) THEN
                RAISE EXCEPTION
                    'commerce_runtime authentication privileges do not match migration 0004';
            END IF;
        END $$
        """)
    )
    op.execute(
        sa.text(
            "REVOKE SELECT, INSERT, UPDATE ON TABLE admin_credentials, admin_sessions, "
            "admin_login_throttles FROM commerce_runtime"
        )
    )
    op.execute(
        sa.text("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1
                FROM unnest(ARRAY[
                    'admin_credentials', 'admin_sessions',
                    'admin_login_throttles', 'admin_login_rate_limits'
                ]) authentication_tables(table_name)
                CROSS JOIN unnest(ARRAY[
                    'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE',
                    'REFERENCES', 'TRIGGER'
                ]) privileges(privilege_type)
                WHERE pg_catalog.has_table_privilege(
                    'commerce_runtime', table_name, privilege_type
                )
                   OR (
                       privilege_type = 'UPDATE'
                       AND pg_catalog.has_any_column_privilege(
                           'commerce_runtime', table_name, 'UPDATE'
                       )
                   )
            ) THEN
                RAISE EXCEPTION
                    'commerce_runtime retains authentication access after migration 0009';
            END IF;
        END $$
        """)
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "GRANT SELECT, INSERT, UPDATE ON TABLE admin_credentials, admin_sessions, "
            "admin_login_throttles TO commerce_runtime"
        )
    )
