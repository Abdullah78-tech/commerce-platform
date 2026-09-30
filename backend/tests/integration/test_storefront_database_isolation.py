"""Phase 3I-B dedicated storefront database-role isolation checks."""

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.core.config import get_settings, validate_database_url
from app.database.session import dispose_session_factories
from app.main import create_application

MIGRATION_URL = os.getenv("PHASE3IB_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3IB_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3IB_AUTH_DATABASE_URL", "")
STOREFRONT_URL = os.getenv("PHASE3IB_STOREFRONT_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3IB_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]

STOREFRONT_TABLES = frozenset(
    {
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
        "storefront_published_configurations",
    }
)
SENSITIVE_TABLES = frozenset(
    {
        "users",
        "store_memberships",
        "platform_role_assignments",
        "audit_logs",
        "admin_credentials",
        "admin_sessions",
        "admin_login_throttles",
        "admin_login_rate_limits",
        "promotions",
        "promotion_scope_assignments",
        "inventory_movements",
        "inventory_operations",
    }
)
RUNTIME_FUNCTIONS = frozenset(
    {
        "guard_product_option_topology()",
        "guard_product_variant_lifecycle()",
        "validate_product_variant_combination(uuid,uuid,uuid)",
        "validate_product_variant_combination_trigger()",
    }
)

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL, STOREFRONT_URL)),
    reason="requires a newly named disposable Phase 3I-B PostgreSQL 18 database",
)


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


async def _preflight() -> None:
    if os.getenv("PHASE3IB_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3I-B disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3ib_test_"):
        raise RuntimeError("Use a newly named phase3ib_test_ database")
    identities: list[tuple[object, ...]] = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
        (STOREFRONT_URL, "commerce_storefront_app"),
    ):
        validate_database_url("Phase 3I-B test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3I-B database")
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                identity = (
                    await connection.execute(
                        sa.text(
                            "SELECT current_database(), current_schema(), "
                            "(SELECT oid FROM pg_database WHERE datname=current_database()), "
                            "current_setting('server_version_num')::integer"
                        )
                    )
                ).one()
                occupied = await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n
                    ON n.oid=c.relnamespace WHERE n.nspname='public'
                    AND c.relkind IN ('r','p','v','m','f','S'))
                    """)
                )
                if identity[0] != EXPECTED_DATABASE or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing an existing or unexpected database")
                if identity[3] < 180000:
                    raise RuntimeError("PostgreSQL 18 is required")
                identities.append(tuple(identity))
        finally:
            await engine.dispose()
    if any(identity != identities[0] for identity in identities[1:]):
        raise RuntimeError("Phase 3I-B database identities differ")


@pytest.fixture(scope="module")
def migrated_database() -> Iterator[None]:
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("AUTH_DATABASE_URL", AUTH_URL)
        environment.setenv("STOREFRONT_DATABASE_URL", STOREFRONT_URL)
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        environment.setenv("COMMERCE_TRUSTED_HOSTS", '["unknown.example.com"]')
        get_settings.cache_clear()
        command.upgrade(_config(), "head")
        try:
            yield
        finally:
            asyncio.run(dispose_session_factories())
            command.downgrade(_config(), "base")
            get_settings.cache_clear()


async def _effective_table_privileges(
    connection: AsyncConnection, role: str, privilege: str
) -> set[str]:
    return set(
        (
            await connection.execute(
                sa.text("""
                SELECT c.relname
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                  AND pg_catalog.has_table_privilege(
                      :role, pg_catalog.format('%I.%I', n.nspname, c.relname), :privilege
                  )
                ORDER BY c.relname
                """),
                {"role": role, "privilege": privilege},
            )
        ).scalars()
    )


async def test_storefront_roles_membership_and_exact_grants(
    migrated_database: None,
) -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            roles = {
                row.rolname: row
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT rolname, rolcanlogin, rolinherit, rolsuper, rolcreatedb,
                               rolcreaterole, rolreplication, rolbypassrls
                        FROM pg_catalog.pg_roles
                        WHERE rolname IN ('commerce_storefront', 'commerce_storefront_app')
                        """)
                    )
                ).all()
            }
            assert set(roles) == {"commerce_storefront", "commerce_storefront_app"}
            assert roles["commerce_storefront"].rolcanlogin is False
            assert roles["commerce_storefront_app"].rolcanlogin is True
            assert roles["commerce_storefront_app"].rolinherit is True
            assert all(
                not getattr(role, flag)
                for role in roles.values()
                for flag in (
                    "rolsuper",
                    "rolcreatedb",
                    "rolcreaterole",
                    "rolreplication",
                    "rolbypassrls",
                )
            )
            memberships = (
                await connection.execute(
                    sa.text("""
                    SELECT granted.rolname, member.rolname, membership.admin_option
                    FROM pg_catalog.pg_auth_members membership
                    JOIN pg_catalog.pg_roles granted ON granted.oid = membership.roleid
                    JOIN pg_catalog.pg_roles member ON member.oid = membership.member
                    WHERE granted.rolname LIKE 'commerce_storefront%'
                       OR member.rolname LIKE 'commerce_storefront%'
                    ORDER BY granted.rolname, member.rolname
                    """)
                )
            ).all()
            assert memberships == [("commerce_storefront", "commerce_storefront_app", False)]

            direct = {
                (row.relname, row.privilege_type, row.is_grantable)
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT c.relname, acl.privilege_type, acl.is_grantable
                        FROM pg_catalog.pg_class c
                        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(
                            c.relacl, pg_catalog.acldefault('r', c.relowner)
                        )) acl
                        JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        WHERE n.nspname = 'public'
                          AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                          AND grantee.rolname = 'commerce_storefront'
                        ORDER BY c.relname, acl.privilege_type
                        """)
                    )
                ).all()
            }
            assert direct == {(table, "SELECT", False) for table in STOREFRONT_TABLES}
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                    CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) acl
                    WHERE n.nspname = 'public'
                      AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                      AND acl.grantee IN (
                          0,
                          (SELECT oid FROM pg_roles
                           WHERE rolname = 'commerce_storefront_app')
                      )
                )
                """)
            )
            function_grants = {
                (row.signature, row.grantee, row.privilege_type, row.is_grantable)
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT function.oid::regprocedure::text AS signature,
                               COALESCE(grantee.rolname, 'PUBLIC') AS grantee,
                               acl.privilege_type, acl.is_grantable
                        FROM pg_catalog.pg_proc function
                        JOIN pg_catalog.pg_namespace namespace
                          ON namespace.oid = function.pronamespace
                        CROSS JOIN LATERAL pg_catalog.aclexplode(function.proacl) acl
                        LEFT JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        WHERE namespace.nspname = 'public'
                          AND (
                              acl.grantee = 0
                              OR grantee.rolname IN (
                                  'commerce_runtime', 'commerce_storefront',
                                  'commerce_storefront_app'
                              )
                          )
                        ORDER BY signature, grantee, acl.privilege_type
                        """)
                    )
                ).all()
            }
            assert function_grants == {
                (function, "commerce_runtime", "EXECUTE", False) for function in RUNTIME_FUNCTIONS
            }
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_proc function
                    JOIN pg_catalog.pg_namespace namespace
                      ON namespace.oid = function.pronamespace
                    WHERE namespace.nspname = 'public'
                      AND has_function_privilege(
                          'commerce_storefront_app', function.oid, 'EXECUTE'
                      )
                )
                """)
            )
            assert await _effective_table_privileges(
                connection, "commerce_storefront", "SELECT"
            ) == set(STOREFRONT_TABLES)
            assert await _effective_table_privileges(
                connection, "commerce_storefront_app", "SELECT"
            ) == set(STOREFRONT_TABLES)
            assert STOREFRONT_TABLES.isdisjoint(
                await _effective_table_privileges(connection, "commerce_auth", "SELECT")
            )
            for privilege in (
                "INSERT",
                "UPDATE",
                "DELETE",
                "TRUNCATE",
                "REFERENCES",
                "TRIGGER",
            ):
                assert not await _effective_table_privileges(
                    connection, "commerce_storefront_app", privilege
                )

            assert await connection.scalar(
                sa.text(
                    "SELECT has_database_privilege('commerce_storefront_app', "
                    "current_database(), 'CONNECT')"
                )
            )
            assert await connection.scalar(
                sa.text("SELECT has_schema_privilege('commerce_storefront_app', 'public', 'USAGE')")
            )
            base_direct = {
                (row.object_type, row.grantee, row.privilege_type, row.is_grantable)
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT 'database' AS object_type, grantee.rolname AS grantee,
                               acl.privilege_type, acl.is_grantable
                        FROM pg_catalog.pg_database database
                        CROSS JOIN LATERAL pg_catalog.aclexplode(database.datacl) acl
                        JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        WHERE database.datname = current_database()
                          AND grantee.rolname LIKE 'commerce_storefront%'
                        UNION ALL
                        SELECT 'schema', grantee.rolname, acl.privilege_type,
                               acl.is_grantable
                        FROM pg_catalog.pg_namespace namespace
                        CROSS JOIN LATERAL pg_catalog.aclexplode(namespace.nspacl) acl
                        JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        WHERE namespace.nspname = 'public'
                          AND grantee.rolname LIKE 'commerce_storefront%'
                        ORDER BY object_type, grantee, privilege_type
                        """)
                    )
                ).all()
            }
            assert base_direct == {
                ("database", "commerce_storefront", "CONNECT", False),
                ("schema", "commerce_storefront", "USAGE", False),
            }
            for privilege in ("CREATE", "TEMP"):
                assert not await connection.scalar(
                    sa.text(
                        "SELECT has_database_privilege('commerce_storefront_app', "
                        "current_database(), :privilege)"
                    ),
                    {"privilege": privilege},
                )
            assert not await connection.scalar(
                sa.text(
                    "SELECT has_schema_privilege('commerce_storefront_app', 'public', 'CREATE')"
                )
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'S'
                      AND (
                        has_sequence_privilege('commerce_storefront_app', c.oid, 'USAGE')
                        OR has_sequence_privilege('commerce_storefront_app', c.oid, 'SELECT')
                        OR has_sequence_privilege('commerce_storefront_app', c.oid, 'UPDATE')
                      )
                )
                """)
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_class c
                    JOIN pg_catalog.pg_roles owner ON owner.oid = c.relowner
                    WHERE owner.rolname IN ('commerce_storefront', 'commerce_storefront_app')
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_namespace n
                    JOIN pg_catalog.pg_roles owner ON owner.oid = n.nspowner
                    WHERE owner.rolname IN ('commerce_storefront', 'commerce_storefront_app')
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_database d
                    JOIN pg_catalog.pg_roles owner ON owner.oid = d.datdba
                    WHERE owner.rolname IN ('commerce_storefront', 'commerce_storefront_app')
                    UNION ALL
                    SELECT 1 FROM pg_catalog.pg_proc function
                    JOIN pg_catalog.pg_roles owner ON owner.oid = function.proowner
                    WHERE owner.rolname IN ('commerce_storefront', 'commerce_storefront_app')
                )
                """)
            )
            assert SENSITIVE_TABLES.isdisjoint(
                await _effective_table_privileges(connection, "commerce_storefront_app", "SELECT")
            )
    finally:
        await engine.dispose()


async def test_storefront_login_can_read_only_the_query_surface_and_cannot_mutate(
    migrated_database: None,
) -> None:
    engine = create_async_engine(STOREFRONT_URL)
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(sa.text("SELECT current_user")) == (
                "commerce_storefront_app"
            )
            for table in sorted(STOREFRONT_TABLES):
                await connection.execute(sa.text(f'SELECT 1 FROM "{table}" LIMIT 0'))
        for table in sorted(SENSITIVE_TABLES):
            with pytest.raises(DBAPIError):
                async with engine.connect() as connection:
                    await connection.execute(sa.text(f'SELECT 1 FROM "{table}" LIMIT 0'))
        statements = (
            "INSERT INTO stores DEFAULT VALUES",
            "UPDATE stores SET name = name WHERE false",
            "DELETE FROM stores WHERE false",
            "TRUNCATE TABLE stores",
        )
        for statement in statements:
            with pytest.raises(DBAPIError):
                async with engine.begin() as connection:
                    await connection.execute(sa.text(statement))
    finally:
        await engine.dispose()


async def test_storefront_endpoint_uses_dedicated_login_and_bad_credentials_fail_closed(
    migrated_database: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = create_application()
    async with AsyncClient(
        transport=ASGITransport(app=application, raise_app_exceptions=False),
        base_url="https://unknown.example.com",
    ) as client:
        response = await client.get("/api/v1/storefront")
    assert response.status_code == 404

    wrong_url = (
        make_url(STOREFRONT_URL)
        .set(password="DefinitelyWrong9Q7z")
        .render_as_string(hide_password=False)
    )
    monkeypatch.setenv("STOREFRONT_DATABASE_URL", wrong_url)
    get_settings.cache_clear()
    await dispose_session_factories()
    wrong_application = create_application()
    async with AsyncClient(
        transport=ASGITransport(app=wrong_application, raise_app_exceptions=False),
        base_url="https://unknown.example.com",
    ) as client:
        failed = await client.get("/api/v1/storefront")
    assert failed.status_code == 500
    assert failed.headers["cache-control"] == "no-store"
    assert failed.json() == {"detail": {"code": "storefront_unavailable"}}
    assert "password" not in failed.text.lower()
    await dispose_session_factories()
    get_settings.cache_clear()


async def _privilege_snapshot() -> list[tuple[object, ...]]:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            return [
                tuple(row)
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT 'table' AS object_type, c.relname AS object_name,
                               COALESCE(grantee.rolname, 'PUBLIC') AS grantee,
                               acl.privilege_type, grantor.rolname AS grantor,
                               acl.is_grantable
                        FROM pg_catalog.pg_class c
                        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(
                            c.relacl, pg_catalog.acldefault('r', c.relowner)
                        )) acl
                        LEFT JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        JOIN pg_catalog.pg_roles grantor ON grantor.oid = acl.grantor
                        WHERE n.nspname = 'public'
                          AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                        UNION ALL
                        SELECT 'function', function.oid::regprocedure::text,
                               COALESCE(grantee.rolname, 'PUBLIC'), acl.privilege_type,
                               grantor.rolname, acl.is_grantable
                        FROM pg_catalog.pg_proc function
                        JOIN pg_catalog.pg_namespace namespace
                          ON namespace.oid = function.pronamespace
                        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(
                            function.proacl,
                            pg_catalog.acldefault('f', function.proowner)
                        )) acl
                        LEFT JOIN pg_catalog.pg_roles grantee ON grantee.oid = acl.grantee
                        JOIN pg_catalog.pg_roles grantor ON grantor.oid = acl.grantor
                        WHERE namespace.nspname = 'public'
                        ORDER BY object_type, object_name, grantee, privilege_type,
                                 grantor, is_grantable
                        """)
                    )
                ).all()
            ]
    finally:
        await engine.dispose()


def test_downgrade_to_0015_restores_exact_privilege_state(
    migrated_database: None,
) -> None:
    try:
        command.downgrade(_config(), "0015")
        before = asyncio.run(_privilege_snapshot())
        command.upgrade(_config(), "head")
        engine = create_async_engine(MIGRATION_URL)

        async def assert_head() -> None:
            try:
                async with engine.connect() as connection:
                    assert await _effective_table_privileges(
                        connection, "commerce_storefront_app", "SELECT"
                    ) == set(STOREFRONT_TABLES)
            finally:
                await engine.dispose()

        asyncio.run(assert_head())
        command.downgrade(_config(), "0015")
        assert asyncio.run(_privilege_snapshot()) == before
    finally:
        command.upgrade(_config(), "head")
