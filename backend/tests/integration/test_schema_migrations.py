import asyncio
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app import models  # noqa: F401 -- register all models for metadata comparison
from app.core.config import get_settings, validate_database_url
from app.database.base import Base

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL: str = os.getenv("PHASE2B_MIGRATION_DATABASE_URL") or ""
RUNTIME_URL: str = os.getenv("PHASE2B_RUNTIME_DATABASE_URL") or ""

requires_database = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 2B PostgreSQL migration and runtime URLs",
)


def alembic_config() -> Config:
    return Config(str(BACKEND_DIRECTORY / "alembic.ini"))


async def scalar(url: str, statement: str, parameters: Mapping[str, Any] | None = None) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            return await connection.scalar(sa.text(statement), parameters or {})
    finally:
        await engine.dispose()


async def execute(url: str, statement: str, parameters: Mapping[str, Any] | None = None) -> None:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(sa.text(statement), parameters or {})
    finally:
        await engine.dispose()


async def expect_database_error(
    url: str,
    statement: str,
    parameters: Mapping[str, Any] | None = None,
    error_type: type[DBAPIError] = DBAPIError,
) -> None:
    with pytest.raises(error_type):
        await execute(url, statement, parameters)


async def metadata_differences(connection: AsyncConnection) -> list[Any]:
    def compare(sync_connection: sa.Connection) -> list[Any]:
        context = MigrationContext.configure(
            sync_connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        return compare_metadata(context, Base.metadata)

    return await connection.run_sync(compare)


async def disposable_database_preflight() -> None:
    """Read-only checks must finish before either Alembic command is reachable."""
    if os.getenv("PHASE2B_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit disposable-test opt-in is required")
    expected = os.getenv("PHASE2B_EXPECTED_DATABASE", "")
    if not expected.startswith("phase2b_test_") or not expected.removeprefix("phase2b_test_"):
        raise RuntimeError("Expected database must have a unique phase2b_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 2B test URL", url, role, False)
    migration = make_url(MIGRATION_URL)
    runtime = make_url(RUNTIME_URL)
    if (
        migration.database != expected
        or runtime.database != expected
        or (migration.host, migration.port or 5432) != (runtime.host, runtime.port or 5432)
    ):
        raise RuntimeError("Both URLs must target the same expected disposable database")
    identities: list[tuple[Any, ...]] = []
    for url in (MIGRATION_URL, RUNTIME_URL):
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                identity = (
                    await connection.execute(
                        sa.text(
                            "SELECT current_database(), current_schema(), "
                            "inet_server_addr()::text, "
                            "inet_server_port(), (SELECT oid FROM pg_database "
                            "WHERE datname = current_database())"
                        )
                    )
                ).one()
                if identity[0] != expected or identity[1] != "public":
                    raise RuntimeError("Unexpected connected database or target schema")
                identities.append(tuple(identity))
                occupied = await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname <> 'information_schema'
                          AND left(n.nspname, 3) <> 'pg_'
                          AND (c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                               OR c.relname = 'alembic_version')
                    )
                """)
                )
                if occupied:
                    raise RuntimeError("Refusing existing database objects or Alembic revision")
        finally:
            await engine.dispose()
    if identities[0] != identities[1]:
        raise RuntimeError("Connected database identities differ")


@contextmanager
def disposable_migrations() -> Iterator[None]:
    asyncio.run(disposable_database_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        get_settings.cache_clear()
        try:
            config = alembic_config()
            command.upgrade(config, "head")
            yield
            command.downgrade(config, "base")
        finally:
            get_settings.cache_clear()


@pytest.fixture(scope="module")
def migrated_database() -> Iterator[None]:
    with disposable_migrations():
        yield
    assert (
        asyncio.run(
            scalar(
                MIGRATION_URL,
                "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'alembic_version'",
            )
        )
        == 0
    )


@requires_database
def test_schema_lifecycle_constraints_ownership_and_runtime_access(
    migrated_database: None,
) -> None:
    async def verify() -> None:
        migration_engine = create_async_engine(MIGRATION_URL)
        try:
            async with migration_engine.connect() as connection:
                assert await metadata_differences(connection) == []
        finally:
            await migration_engine.dispose()

        tables = await scalar(
            MIGRATION_URL,
            """
            SELECT array_agg(tablename ORDER BY tablename)
            FROM pg_tables
            WHERE schemaname = 'public' AND tablename <> 'alembic_version'
            """,
        )
        assert tables == [
            "admin_credentials",
            "admin_login_rate_limits",
            "admin_login_throttles",
            "admin_sessions",
            "audit_logs",
            "categories",
            "collections",
            "currencies",
            "platform_role_assignments",
            "price_lists",
            "product_category_assignments",
            "product_collection_assignments",
            "product_option_values",
            "product_options",
            "product_variant_values",
            "product_variants",
            "products",
            "selling_units",
            "store_currency_settings",
            "store_domains",
            "store_enabled_currencies",
            "store_memberships",
            "stores",
            "users",
        ]
        assert await scalar(
            MIGRATION_URL,
            """
            SELECT bool_and(tableowner = 'commerce_migration')
            FROM pg_tables
            WHERE schemaname = 'public'
            """,
        )
        assert not await scalar(
            MIGRATION_URL,
            """
            SELECT has_table_privilege('commerce_runtime', 'admin_login_rate_limits', 'SELECT')
                OR has_table_privilege('commerce_runtime', 'admin_login_rate_limits', 'INSERT')
                OR has_table_privilege('commerce_runtime', 'admin_login_rate_limits', 'UPDATE')
                OR has_table_privilege('commerce_runtime', 'admin_login_rate_limits', 'DELETE')
            """,
        )
        assert await scalar(
            MIGRATION_URL,
            """
            SELECT bool_and(
                has_table_privilege('commerce_runtime', table_name, 'SELECT')
                AND has_table_privilege('commerce_runtime', table_name, 'INSERT')
                AND has_table_privilege('commerce_runtime', table_name, 'UPDATE')
                AND NOT has_table_privilege('commerce_runtime', table_name, 'DELETE')
            )
            FROM unnest(ARRAY[
                'categories', 'collections', 'products',
                'product_category_assignments', 'product_collection_assignments'
            ]) AS granted(table_name)
            """,
        )
        assert not await scalar(
            MIGRATION_URL,
            """
            SELECT EXISTS (
                SELECT 1 FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relowner = 'commerce_runtime'::regrole
            )
            """,
        )
        assert not await scalar(
            MIGRATION_URL,
            "SELECT EXISTS (SELECT 1 FROM pg_class WHERE relkind = 'S')",
        )

        store_id = await scalar(
            RUNTIME_URL,
            "INSERT INTO stores (name, slug) VALUES ('Alpha Store', 'alpha-store') RETURNING id",
        )
        second_store_id = await scalar(
            RUNTIME_URL,
            "INSERT INTO stores (name, slug) VALUES ('Beta Store', 'beta-store') RETURNING id",
        )
        user_id = await scalar(
            RUNTIME_URL,
            """
            INSERT INTO users (email, display_name)
            VALUES ('Owner@Example.com', 'Owner') RETURNING id
            """,
        )
        second_user_id = await scalar(
            RUNTIME_URL,
            "INSERT INTO users (email) VALUES ('second@example.com') RETURNING id",
        )
        assert isinstance(store_id, UUID)
        assert await scalar(RUNTIME_URL, "SELECT uuid_extract_version(:id)", {"id": store_id}) == 7
        assert (
            await scalar(
                RUNTIME_URL,
                "SELECT pg_typeof(created_at)::text FROM stores WHERE id = :id",
                {"id": store_id},
            )
            == "timestamp with time zone"
        )

        for table, row_id, alternate in (
            ("stores", store_id, "suspended"),
            ("users", user_id, "disabled"),
        ):
            assert (
                await scalar(
                    RUNTIME_URL, f"SELECT status FROM {table} WHERE id = :id", {"id": row_id}
                )
                == "active"
            )
            await execute(
                RUNTIME_URL,
                f"UPDATE {table} SET status = :status WHERE id = :id",
                {"status": alternate, "id": row_id},
            )
            for invalid in (None, "unsupported"):
                await expect_database_error(
                    RUNTIME_URL,
                    f"UPDATE {table} SET status = :status WHERE id = :id",
                    {"status": invalid, "id": row_id},
                    IntegrityError,
                )
            await execute(
                RUNTIME_URL, f"UPDATE {table} SET status = 'active' WHERE id = :id", {"id": row_id}
            )

        await execute(
            RUNTIME_URL,
            "UPDATE users SET deleted_at = CURRENT_TIMESTAMP WHERE id = :id",
            {"id": user_id},
        )
        await expect_database_error(
            RUNTIME_URL,
            "INSERT INTO users (email) VALUES ('owner@example.com')",
            error_type=IntegrityError,
        )

        await execute(
            RUNTIME_URL,
            """
            INSERT INTO store_domains (store_id, hostname, is_primary)
            VALUES (:store_id, 'shop.example.com', true)
            """,
            {"store_id": store_id},
        )
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO store_domains (store_id, hostname, is_primary)
            VALUES (:store_id, 'www.example.com', true)
            """,
            {"store_id": store_id},
            IntegrityError,
        )
        await execute(
            RUNTIME_URL,
            """
            UPDATE store_domains SET deleted_at = CURRENT_TIMESTAMP
            WHERE hostname = 'shop.example.com'
            """,
        )
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO store_domains (store_id, hostname)
            VALUES (:store_id, 'shop.example.com')
            """,
            {"store_id": second_store_id},
            IntegrityError,
        )
        await execute(
            RUNTIME_URL,
            """
            INSERT INTO store_domains (store_id, hostname, is_primary)
            VALUES (:store_id, 'www.example.com', true)
            """,
            {"store_id": store_id},
        )

        await execute(
            RUNTIME_URL,
            """
            INSERT INTO platform_role_assignments (user_id, role)
            VALUES (:user_id, 'platform_super_admin')
            """,
            {"user_id": user_id},
        )
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO platform_role_assignments (user_id, role)
            VALUES (:user_id, 'platform_super_admin')
            """,
            {"user_id": second_user_id},
            IntegrityError,
        )
        await execute(
            RUNTIME_URL,
            """
            UPDATE platform_role_assignments
            SET revoked_at = CURRENT_TIMESTAMP, revoked_by_user_id = :actor_id
            WHERE user_id = :user_id AND revoked_at IS NULL
            """,
            {"actor_id": second_user_id, "user_id": user_id},
        )
        await execute(
            RUNTIME_URL,
            """
            INSERT INTO platform_role_assignments (user_id, role, assigned_by_user_id)
            VALUES (:user_id, 'platform_super_admin', :actor_id)
            """,
            {"user_id": second_user_id, "actor_id": user_id},
        )
        assert await scalar(RUNTIME_URL, "SELECT count(*) FROM platform_role_assignments") == 2

        await execute(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role)
            VALUES (:store_id, :user_id, 'store_owner')
            """,
            {"store_id": store_id, "user_id": user_id},
        )
        assert await scalar(RUNTIME_URL, "SELECT status FROM store_memberships") == "active"
        for status, revoked, actor in (
            (None, False, False),
            ("unsupported", False, False),
            ("revoked", False, False),
            ("active", True, True),
            ("suspended", True, True),
            ("revoked", True, False),
            ("active", False, True),
        ):
            await expect_database_error(
                RUNTIME_URL,
                "UPDATE store_memberships SET status = :status, "
                "revoked_at = CASE WHEN :revoked THEN CURRENT_TIMESTAMP ELSE NULL END, "
                "revoked_by_user_id = :actor",
                {"status": status, "revoked": revoked, "actor": user_id if actor else None},
                IntegrityError,
            )
        await execute(RUNTIME_URL, "UPDATE store_memberships SET status = 'suspended'")
        # Suspension retains both the user/store and owner uniqueness reservations.
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role)
            VALUES (:store_id, :user_id, 'viewer')
            """,
            {"store_id": store_id, "user_id": user_id},
            IntegrityError,
        )
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role)
            VALUES (:store_id, :user_id, 'store_owner')
            """,
            {"store_id": store_id, "user_id": second_user_id},
            IntegrityError,
        )
        await expect_database_error(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role)
            VALUES (:store_id, :user_id, 'unsupported')
            """,
            {"store_id": second_store_id, "user_id": second_user_id},
            IntegrityError,
        )
        await execute(
            RUNTIME_URL,
            """
            UPDATE store_memberships
            SET status = 'revoked', revoked_at = CURRENT_TIMESTAMP, revoked_by_user_id = :actor_id
            WHERE store_id = :store_id AND user_id = :user_id AND revoked_at IS NULL
            """,
            {"actor_id": second_user_id, "store_id": store_id, "user_id": user_id},
        )
        await execute(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role, assigned_by_user_id)
            VALUES (:store_id, :user_id, 'store_owner', :actor_id)
            """,
            {
                "store_id": store_id,
                "user_id": second_user_id,
                "actor_id": user_id,
            },
        )
        await execute(
            RUNTIME_URL,
            """
            INSERT INTO store_memberships (store_id, user_id, role, assigned_by_user_id)
            VALUES (:store_id, :user_id, 'viewer', :actor_id)
            """,
            {
                "store_id": second_store_id,
                "user_id": second_user_id,
                "actor_id": user_id,
            },
        )

        for scope, target, actor, valid in (
            ("store", store_id, user_id, True),
            ("store", None, user_id, False),
            ("store", store_id, None, False),
            ("platform", None, user_id, True),
            ("platform", store_id, user_id, True),
            ("platform", None, None, False),
            ("platform", store_id, None, False),
            ("system", None, None, True),
            ("system", store_id, None, True),
            ("unsupported", store_id, user_id, False),
            (None, store_id, user_id, False),
        ):
            statement = (
                "INSERT INTO audit_logs (authorization_scope, store_id, actor_user_id, "
                "action, subject_type) VALUES (:scope, :store, :actor, 'test.event', 'store')"
            )
            parameters = {"scope": scope, "store": target, "actor": actor}
            if valid:
                await execute(RUNTIME_URL, statement, parameters)
            else:
                await expect_database_error(RUNTIME_URL, statement, parameters, IntegrityError)

        audit_id = await scalar(
            RUNTIME_URL,
            """
            INSERT INTO audit_logs
                (authorization_scope, store_id, actor_user_id, action, subject_type, subject_id)
            VALUES ('store', :store_id, :actor_id, 'store.updated', 'store', :store_id)
            RETURNING id
            """,
            {"store_id": store_id, "actor_id": second_user_id},
        )
        await expect_database_error(
            RUNTIME_URL,
            "UPDATE audit_logs SET action = 'tampered' WHERE id = :id",
            {"id": audit_id},
        )
        await expect_database_error(
            RUNTIME_URL,
            "DELETE FROM audit_logs WHERE id = :id",
            {"id": audit_id},
        )
        await expect_database_error(RUNTIME_URL, "CREATE TABLE forbidden (id integer)")
        await expect_database_error(RUNTIME_URL, "ALTER ROLE commerce_runtime CREATEDB")
        await expect_database_error(
            RUNTIME_URL, "DELETE FROM stores WHERE id = :id", {"id": store_id}
        )

        assert await scalar(
            MIGRATION_URL,
            """
            SELECT has_table_privilege('commerce_runtime', 'audit_logs', 'INSERT')
               AND has_table_privilege('commerce_runtime', 'audit_logs', 'SELECT')
               AND NOT has_table_privilege('commerce_runtime', 'audit_logs', 'UPDATE')
               AND NOT has_table_privilege('commerce_runtime', 'audit_logs', 'DELETE')
               AND NOT has_table_privilege('commerce_runtime', 'stores', 'DELETE')
            """,
        )
        assert await scalar(
            MIGRATION_URL,
            """
            SELECT bool_and(
                has_table_privilege('commerce_runtime', table_name, 'SELECT')
                AND has_table_privilege('commerce_runtime', table_name, 'INSERT')
                AND has_table_privilege('commerce_runtime', table_name, 'UPDATE')
                AND NOT has_table_privilege('commerce_runtime', table_name, 'DELETE')
            )
            FROM unnest(ARRAY[
                'admin_credentials', 'admin_sessions', 'admin_login_throttles'
            ]) AS granted(table_name)
            """,
        )
        assert await scalar(
            MIGRATION_URL,
            """
            SELECT bool_and(
                has_table_privilege('commerce_runtime', table_name, 'SELECT')
                AND has_table_privilege('commerce_runtime', table_name, 'INSERT')
                AND NOT has_table_privilege('commerce_runtime', table_name, 'UPDATE')
                AND NOT has_table_privilege('commerce_runtime', table_name, 'DELETE')
            )
            FROM unnest(ARRAY[
                'store_currency_settings', 'store_enabled_currencies', 'price_lists'
            ]) AS granted(table_name)
            """,
        )
        assert await scalar(
            MIGRATION_URL,
            """
            SELECT has_table_privilege('commerce_runtime', 'currencies', 'SELECT')
               AND NOT has_table_privilege('commerce_runtime', 'currencies', 'INSERT')
               AND NOT has_table_privilege('commerce_runtime', 'currencies', 'UPDATE')
               AND NOT has_table_privilege('commerce_runtime', 'currencies', 'DELETE')
            """,
        )

    asyncio.run(verify())


@requires_database
def test_existing_database_refusal_makes_no_changes(migrated_database: None) -> None:
    async def snapshot() -> list[Any]:
        engine = create_async_engine(MIGRATION_URL)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                tables = (
                    (
                        await connection.execute(
                            sa.text(
                                "SELECT tablename FROM pg_tables "
                                "WHERE schemaname = 'public' ORDER BY tablename"
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                rows = []
                for table in tables:
                    quoted = connection.dialect.identifier_preparer.quote(table)
                    rows.append(
                        (
                            table,
                            (
                                await connection.execute(
                                    sa.text(
                                        f"SELECT row_to_json(t)::text FROM {quoted} t "
                                        "ORDER BY row_to_json(t)::text"
                                    )
                                )
                            )
                            .scalars()
                            .all(),
                        )
                    )
                return [await metadata_differences(connection), rows]
        finally:
            await engine.dispose()

    before = asyncio.run(snapshot())
    with (
        patch.object(command, "upgrade") as upgrade,
        patch.object(command, "downgrade") as downgrade,
    ):
        with pytest.raises(RuntimeError, match="Refusing existing database"):
            with disposable_migrations():
                pytest.fail("An occupied database must never reach migration execution")
        upgrade.assert_not_called()
        downgrade.assert_not_called()
    assert asyncio.run(snapshot()) == before


@pytest.mark.parametrize(
    "case",
    [
        "opt_in",
        "expected",
        "different_database",
        "different_host",
        "missing_runtime",
        "query_override",
    ],
)
def test_unsafe_configuration_refused_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    monkeypatch.setenv("PHASE2B_DISPOSABLE_TEST_OPT_IN", "yes")
    monkeypatch.setenv("PHASE2B_EXPECTED_DATABASE", "phase2b_test_safety")
    migration = "postgresql+asyncpg://commerce_migration:placeholder@localhost/phase2b_test_safety"
    runtime = "postgresql+asyncpg://commerce_runtime:placeholder@localhost/phase2b_test_safety"
    if case == "opt_in":
        monkeypatch.delenv("PHASE2B_DISPOSABLE_TEST_OPT_IN")
    elif case == "expected":
        monkeypatch.setenv("PHASE2B_EXPECTED_DATABASE", "commerce")
    elif case == "different_database":
        runtime = runtime.replace("phase2b_test_safety", "commerce")
    elif case == "different_host":
        runtime = runtime.replace("localhost", "another-host")
    elif case == "missing_runtime":
        runtime = ""
    else:
        runtime += "?database=commerce"
    monkeypatch.setitem(globals(), "MIGRATION_URL", migration)
    monkeypatch.setitem(globals(), "RUNTIME_URL", runtime)
    with patch(f"{__name__}.create_async_engine") as engine:
        with pytest.raises((RuntimeError, ValueError)):
            asyncio.run(disposable_database_preflight())
        engine.assert_not_called()
