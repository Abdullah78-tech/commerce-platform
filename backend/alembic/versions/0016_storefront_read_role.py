"""Grant the public storefront its dedicated read-only table surface.

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STOREFRONT_TABLES: tuple[str, ...] = (
    "stores",
    "store_domains",
    "currencies",
    "store_currency_settings",
    "price_lists",
    "categories",
    "collections",
    "products",
    "product_descriptions",
    "product_variants",
    "product_variant_prices",
    "product_category_assignments",
    "product_collection_assignments",
    "media_assets",
    "product_media_assignments",
    "variant_media_assignments",
    "product_options",
    "product_option_values",
    "product_variant_values",
    "attribute_definitions",
    "attribute_choices",
    "category_attribute_assignments",
    "product_attribute_values",
    "inventory_locations",
    "inventory_levels",
)
LEGACY_PUBLIC_FUNCTIONS: tuple[str, ...] = (
    "public.validate_product_variant_combination(uuid, uuid, uuid)",
    "public.validate_product_variant_combination_trigger()",
    "public.guard_product_option_topology()",
    "public.guard_product_variant_lifecycle()",
)


def _qualified_tables() -> str:
    return ", ".join(f'public."{table}"' for table in STOREFRONT_TABLES)


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE
                storefront_group pg_catalog.pg_roles%ROWTYPE;
                storefront_login pg_catalog.pg_roles%ROWTYPE;
            BEGIN
                SELECT * INTO storefront_group
                FROM pg_catalog.pg_roles
                WHERE rolname = 'commerce_storefront';
                IF NOT FOUND OR storefront_group.rolcanlogin OR storefront_group.rolsuper
                    OR storefront_group.rolcreatedb OR storefront_group.rolcreaterole
                    OR storefront_group.rolreplication OR storefront_group.rolbypassrls THEN
                    RAISE EXCEPTION 'commerce_storefront is not safely provisioned';
                END IF;

                SELECT * INTO storefront_login
                FROM pg_catalog.pg_roles
                WHERE rolname = 'commerce_storefront_app';
                IF NOT FOUND OR NOT storefront_login.rolcanlogin
                    OR NOT storefront_login.rolinherit OR storefront_login.rolsuper
                    OR storefront_login.rolcreatedb OR storefront_login.rolcreaterole
                    OR storefront_login.rolreplication OR storefront_login.rolbypassrls THEN
                    RAISE EXCEPTION 'commerce_storefront_app is not safely provisioned';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM pg_catalog.pg_auth_members
                    WHERE member = storefront_group.oid
                ) OR (
                    SELECT pg_catalog.count(*)
                    FROM pg_catalog.pg_auth_members
                    WHERE member = storefront_login.oid
                ) <> 1 OR NOT EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_auth_members
                    WHERE roleid = storefront_group.oid
                      AND member = storefront_login.oid
                      AND NOT admin_option
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_auth_members
                    WHERE roleid = storefront_group.oid
                      AND member <> storefront_login.oid
                ) THEN
                    RAISE EXCEPTION 'Storefront role membership is not safely provisioned';
                END IF;

                IF NOT pg_catalog.has_database_privilege(
                    'commerce_storefront', current_database(), 'CONNECT'
                ) OR pg_catalog.has_database_privilege(
                    'commerce_storefront', current_database(), 'CREATE'
                ) OR pg_catalog.has_database_privilege(
                    'commerce_storefront', current_database(), 'TEMP'
                ) OR NOT pg_catalog.has_schema_privilege(
                    'commerce_storefront', 'public', 'USAGE'
                ) OR pg_catalog.has_schema_privilege(
                    'commerce_storefront', 'public', 'CREATE'
                ) THEN
                    RAISE EXCEPTION 'Storefront base privileges are not safely provisioned';
                END IF;

                IF EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_class object
                    JOIN pg_catalog.pg_namespace namespace
                      ON namespace.oid = object.relnamespace
                    CROSS JOIN LATERAL pg_catalog.aclexplode(object.relacl) privilege
                    WHERE namespace.nspname = 'public'
                      AND privilege.grantee IN (
                          storefront_group.oid, storefront_login.oid
                      )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_attribute attribute
                    CROSS JOIN LATERAL pg_catalog.aclexplode(attribute.attacl) privilege
                    WHERE privilege.grantee IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_proc function
                    CROSS JOIN LATERAL pg_catalog.aclexplode(function.proacl) privilege
                    WHERE privilege.grantee IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_database database
                    CROSS JOIN LATERAL pg_catalog.aclexplode(database.datacl) privilege
                    WHERE database.datname = current_database()
                      AND (
                          privilege.grantee = storefront_login.oid
                          OR (
                              privilege.grantee = storefront_group.oid
                              AND (
                                  privilege.privilege_type <> 'CONNECT'
                                  OR privilege.is_grantable
                              )
                          )
                      )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_namespace namespace
                    CROSS JOIN LATERAL pg_catalog.aclexplode(namespace.nspacl) privilege
                    WHERE namespace.nspname = 'public'
                      AND (
                          privilege.grantee = storefront_login.oid
                          OR (
                              privilege.grantee = storefront_group.oid
                              AND (
                                  privilege.privilege_type <> 'USAGE'
                                  OR privilege.is_grantable
                              )
                          )
                      )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_class object
                    WHERE object.relowner IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_namespace namespace
                    WHERE namespace.nspowner IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_database database
                    WHERE database.datdba IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_proc function
                    WHERE function.proowner IN (
                        storefront_group.oid, storefront_login.oid
                    )
                ) THEN
                    RAISE EXCEPTION 'Storefront roles have unexpected grants or ownership';
                END IF;
            END $$
            """
        )
    )
    op.execute(sa.text(f"GRANT SELECT ON TABLE {_qualified_tables()} TO commerce_storefront"))
    for function in LEGACY_PUBLIC_FUNCTIONS:
        op.execute(
            sa.text(
                f"REVOKE ALL PRIVILEGES ON FUNCTION {function} "
                "FROM PUBLIC, commerce_storefront, commerce_storefront_app"
            )
        )
        op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {function} TO commerce_runtime"))


def downgrade() -> None:
    op.execute(sa.text(f"REVOKE SELECT ON TABLE {_qualified_tables()} FROM commerce_storefront"))
    for function in LEGACY_PUBLIC_FUNCTIONS:
        op.execute(sa.text(f"REVOKE EXECUTE ON FUNCTION {function} FROM commerce_runtime"))
        op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {function} TO PUBLIC"))
