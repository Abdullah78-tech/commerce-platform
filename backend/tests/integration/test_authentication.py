import asyncio
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.dependencies.authorization import require_store_permission
from app.core.config import Settings, get_settings, validate_database_url
from app.database.session import (
    get_async_engine,
    get_async_session_factory,
    get_auth_async_engine,
    get_auth_async_session_factory,
)
from app.main import create_application
from app.models.admin_credential import AdminCredential
from app.models.admin_login_rate_limit import AdminLoginRateLimit
from app.models.admin_login_throttle import AdminLoginThrottle
from app.models.admin_session import AdminSession
from app.models.audit_log import AuditLog
from app.models.store import Store
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.security.context import StoreAccessContext
from app.security.passwords import hash_password
from app.security.permissions import Permission
from app.services.authentication import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    AuthenticationService,
    BootstrapNotAllowedError,
    InvalidCredentialsError,
    LoginRateLimitedError,
    hash_secret,
)
from app.services.login_limit import LoginLimiter

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE2D_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE2D_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE2D_AUTH_DATABASE_URL", "")
ADMIN_EMAIL = "initial-admin@example.com"
ADMIN_PASSWORD = "initial administrator password"
STORE_ADMIN_EMAIL = "store-admin@example.com"
STORE_ADMIN_PASSWORD = "store administrator password"

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL)),
    reason="requires fresh Phase 2D PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE2D_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 2D disposable-test opt-in is required")
    expected = os.getenv("PHASE2D_EXPECTED_DATABASE", "")
    if not expected.startswith("phase2d_test_") or not expected.removeprefix("phase2d_test_"):
        raise RuntimeError("Expected database must have a unique phase2d_test_ name")
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
    ):
        validate_database_url("Phase 2D test URL", url, role, False)
    migration = make_url(MIGRATION_URL)
    runtime = make_url(RUNTIME_URL)
    auth = make_url(AUTH_URL)
    if (
        migration.database != expected
        or runtime.database != expected
        or auth.database != expected
        or (migration.host, migration.port or 5432) != (runtime.host, runtime.port or 5432)
        or (auth.host, auth.port or 5432) != (runtime.host, runtime.port or 5432)
    ):
        raise RuntimeError("Both URLs must target the expected disposable database")

    identities: list[tuple[Any, ...]] = []
    for url in (MIGRATION_URL, RUNTIME_URL, AUTH_URL):
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                identity = (
                    await connection.execute(
                        sa.text(
                            "SELECT current_database(), current_schema(), "
                            "inet_server_addr()::text, inet_server_port(), "
                            "(SELECT oid FROM pg_database WHERE datname = current_database())"
                        )
                    )
                ).one()
                identities.append(tuple(identity))
                occupied = await connection.scalar(
                    sa.text("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_class c
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE n.nspname <> 'information_schema'
                              AND left(n.nspname, 3) <> 'pg_'
                              AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                        )
                    """)
                )
                if identity[0] != expected or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing a non-empty or unexpected database")
        finally:
            await engine.dispose()
    if identities[0] != identities[1]:
        raise RuntimeError("Connected database identities differ")


@pytest.fixture(scope="module", autouse=True)
def migrated_database() -> Iterator[None]:
    asyncio.run(preflight_disposable_database())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("AUTH_DATABASE_URL", AUTH_URL)
        environment.setenv(
            "COMMERCE_LOGIN_LIMIT_HMAC_KEY", "integration-only-secret-longer-than-32-chars"
        )
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        get_settings.cache_clear()
        get_async_session_factory.cache_clear()
        get_auth_async_session_factory.cache_clear()
        get_async_engine.cache_clear()
        get_auth_async_engine.cache_clear()
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        command.upgrade(config, "head")
        try:
            yield
        finally:
            get_async_session_factory.cache_clear()
            get_auth_async_session_factory.cache_clear()
            get_async_engine.cache_clear()
            get_auth_async_engine.cache_clear()
            command.downgrade(config, "base")
            get_settings.cache_clear()


async def create_initial_data() -> tuple[User, Store, Store]:
    owner_engine = create_async_engine(MIGRATION_URL)
    owner_factory = async_sessionmaker(owner_engine, expire_on_commit=False)
    async with owner_factory.begin() as session:
        await AuthenticationService(session, get_settings()).bootstrap_initial_super_admin(
            email=ADMIN_EMAIL,
            password=ADMIN_PASSWORD,
        )
    async with owner_factory.begin() as session:
        with pytest.raises(BootstrapNotAllowedError):
            await AuthenticationService(session, get_settings()).bootstrap_initial_super_admin(
                email="second-initial-admin@example.com",
                password=ADMIN_PASSWORD,
            )
    factory = get_async_session_factory()
    async with factory.begin() as session:
        store_admin = User(email=STORE_ADMIN_EMAIL, status="active")
        allowed_store = Store(name="Allowed Store", slug="auth-allowed")
        denied_store = Store(name="Denied Store", slug="auth-denied")
        session.add_all([store_admin, allowed_store, denied_store])
        await session.flush()
        session.add(
            StoreMembership(
                store_id=allowed_store.id,
                user_id=store_admin.id,
                status="active",
                role="store_admin",
            )
        )
    async with owner_factory.begin() as session:
        session.add(
            AdminCredential(
                user_id=store_admin.id,
                password_hash=hash_password(STORE_ADMIN_PASSWORD),
            )
        )
    await owner_engine.dispose()
    return store_admin, allowed_store, denied_store


async def set_user_state(user_id: UUID, *, status: str = "active", deleted: bool = False) -> None:
    factory = get_async_session_factory()
    async with factory.begin() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.status = status
        user.deleted_at = datetime.now(UTC) if deleted else None


async def expire_session(token: str) -> None:
    engine = create_async_engine(MIGRATION_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as session:
        admin_session = await session.scalar(
            sa.select(AdminSession).where(AdminSession.token_hash == hash_secret(token))
        )
        assert admin_session is not None
        admin_session.expires_at = admin_session.created_at + timedelta(microseconds=1)
    await engine.dispose()


async def session_is_revoked(token: str) -> bool:
    factory = get_auth_async_session_factory()
    async with factory() as session:
        return bool(
            await session.scalar(
                sa.select(AdminSession.revoked_at.is_not(None)).where(
                    AdminSession.token_hash == hash_secret(token)
                )
            )
        )


async def test_authentication_sessions_csrf_and_store_authorization() -> None:
    store_admin, allowed_store, denied_store = await create_initial_data()
    application = create_application()
    store_reader = require_store_permission(Permission.STORE_READ)

    @application.get("/test-only/stores/{store_id}")
    async def test_store_access(
        context: Annotated[StoreAccessContext, Depends(store_reader)],
    ) -> dict[str, str]:
        return {"store_id": str(context.store_id)}

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        client.cookies.set(SESSION_COOKIE_NAME, "invalid-session")
        invalid = await client.get(f"/test-only/stores/{allowed_store.id}")
        assert invalid.status_code == 401
        client.cookies.clear()

        rejected = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": "incorrect password"},
        )
        assert rejected.status_code == 401
        oversized = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": "oversized@example.com", "password": "x" * 1025},
        )
        assert oversized.status_code == 422

        logged_in = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": STORE_ADMIN_PASSWORD},
        )
        assert logged_in.status_code == 200
        session_token = client.cookies[SESSION_COOKIE_NAME]
        csrf_token = client.cookies[CSRF_COOKIE_NAME]
        assert session_token not in logged_in.text
        factory = get_auth_async_session_factory()
        async with factory() as session:
            stored_token_hash = await session.scalar(
                sa.select(AdminSession.token_hash).where(
                    AdminSession.token_hash == hash_secret(session_token)
                )
            )
            assert stored_token_hash == hash_secret(session_token)
            assert stored_token_hash != session_token

        allowed = await client.get(f"/test-only/stores/{allowed_store.id}")
        denied = await client.get(f"/test-only/stores/{denied_store.id}")
        assert allowed.status_code == 200
        assert denied.status_code == 403

        missing_csrf = await client.post("/api/v1/admin/auth/logout")
        assert missing_csrf.status_code == 403
        wrong_csrf = await client.post(
            "/api/v1/admin/auth/logout", headers={CSRF_HEADER_NAME: "incorrect"}
        )
        assert wrong_csrf.status_code == 403
        logged_out = await client.post(
            "/api/v1/admin/auth/logout", headers={CSRF_HEADER_NAME: csrf_token}
        )
        assert logged_out.status_code == 200
        assert await session_is_revoked(session_token)
        client.cookies.set(SESSION_COOKIE_NAME, session_token)
        after_logout = await client.get(f"/test-only/stores/{allowed_store.id}")
        assert after_logout.status_code == 401
        client.cookies.clear()

        relogin = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": STORE_ADMIN_PASSWORD},
        )
        assert relogin.status_code == 200
        disabled_token = client.cookies[SESSION_COOKIE_NAME]
        await set_user_state(store_admin.id, status="disabled")
        disabled = await client.get(f"/test-only/stores/{allowed_store.id}")
        assert disabled.status_code == 401
        assert await session_is_revoked(disabled_token)

        await set_user_state(store_admin.id)
        client.cookies.clear()
        await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": STORE_ADMIN_PASSWORD},
        )
        deleted_token = client.cookies[SESSION_COOKIE_NAME]
        await set_user_state(store_admin.id, deleted=True)
        deleted = await client.get(f"/test-only/stores/{allowed_store.id}")
        assert deleted.status_code == 401
        assert await session_is_revoked(deleted_token)

        await set_user_state(store_admin.id)
        client.cookies.clear()
        await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": STORE_ADMIN_PASSWORD},
        )
        expired_token = client.cookies[SESSION_COOKIE_NAME]
        await expire_session(expired_token)
        expired = await client.get(f"/test-only/stores/{allowed_store.id}")
        assert expired.status_code == 401
        assert await session_is_revoked(expired_token)

        client.cookies.clear()
        for attempt in range(get_settings().admin_login_max_failures):
            limited = await client.post(
                "/api/v1/admin/auth/login",
                json={"email": "unknown@example.com", "password": "incorrect password"},
            )
            expected = 429 if attempt == get_settings().admin_login_max_failures - 1 else 401
            assert limited.status_code == expected
        still_limited = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": "unknown@example.com", "password": "incorrect password"},
        )
        assert still_limited.status_code == 429
        assert "Retry-After" in still_limited.headers
        async with get_async_session_factory().begin() as session:
            limited_events = await session.scalar(
                sa.select(sa.func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "authentication.login_rate_limited")
            )
            assert limited_events == 1

        client.cookies.clear()
        super_admin_login = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
        assert super_admin_login.status_code == 200
        assert (await client.get(f"/test-only/stores/{allowed_store.id}")).status_code == 200
        assert (await client.get(f"/test-only/stores/{denied_store.id}")).status_code == 200

    factory = get_async_session_factory()
    async with factory() as session:
        actions = set((await session.scalars(sa.select(AuditLog.action))).all())
        assert {
            "authentication.initial_super_admin_created",
            "authentication.login_failed",
            "authentication.login_rate_limited",
            "authentication.login_succeeded",
            "authentication.logout",
            "authorization.platform_store_access",
        } <= actions


async def test_auth_role_flags_grants_and_denials() -> None:
    engine = create_async_engine(AUTH_URL)
    try:
        async with engine.connect() as connection:
            role = (
                await connection.execute(
                    sa.text("""
                    SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
                           rolreplication, rolbypassrls
                    FROM pg_catalog.pg_roles WHERE rolname = current_user
                """)
                )
            ).one()
            assert role == (True, False, False, False, False, False)
            assert await connection.scalar(sa.text("SELECT current_user")) == "commerce_auth"
            assert not await connection.scalar(
                sa.text("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_auth_members memberships
                        WHERE memberships.member = (
                            SELECT oid FROM pg_catalog.pg_roles WHERE rolname = current_user
                        )
                    )
                """)
            )
            assert not await connection.scalar(
                sa.text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')")
            )
            assert not await connection.scalar(
                sa.text("SELECT has_database_privilege(current_user, current_database(), 'TEMP')")
            )
            for table in (
                "users",
                "admin_credentials",
                "admin_sessions",
                "admin_login_throttles",
                "admin_login_rate_limits",
            ):
                assert await connection.scalar(
                    sa.text("SELECT has_table_privilege(current_user, :table, 'SELECT')"),
                    {"table": table},
                )
            for table in (
                "stores",
                "store_memberships",
                "platform_role_assignments",
                "categories",
                "collections",
                "products",
                "product_category_assignments",
                "product_collection_assignments",
                "currencies",
                "store_currency_settings",
                "store_enabled_currencies",
                "price_lists",
                "selling_units",
                "product_options",
                "product_option_values",
                "product_variants",
                "product_variant_values",
                "product_variant_prices",
            ):
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    assert not await connection.scalar(
                        sa.text("SELECT has_table_privilege(current_user, :table, :privilege)"),
                        {"table": table, "privilege": privilege},
                    )
            assert await connection.scalar(
                sa.text("SELECT has_table_privilege(current_user, 'audit_logs', 'INSERT')")
            )
            assert not await connection.scalar(
                sa.text("SELECT has_table_privilege(current_user, 'audit_logs', 'SELECT')")
            )
            table_privileges = {
                "users": {"SELECT"},
                "admin_credentials": {"SELECT"},
                "admin_sessions": {"SELECT", "INSERT"},
                "admin_login_throttles": {"SELECT", "INSERT"},
                "admin_login_rate_limits": {"SELECT", "INSERT"},
                "audit_logs": {"INSERT"},
            }
            for table, expected in table_privileges.items():
                actual = set(
                    (
                        await connection.scalars(
                            sa.text("""
                                SELECT privilege_type
                                FROM information_schema.role_table_grants
                                WHERE grantee = 'commerce_auth' AND table_name = :table
                            """),
                            {"table": table},
                        )
                    ).all()
                )
                assert actual == expected
            for table in (
                "admin_credentials",
                "admin_sessions",
                "admin_login_throttles",
                "admin_login_rate_limits",
                "audit_logs",
            ):
                for privilege in ("DELETE", "TRUNCATE"):
                    assert not await connection.scalar(
                        sa.text("SELECT has_table_privilege(current_user, :table, :privilege)"),
                        {"table": table, "privilege": privilege},
                    )
            for table in (
                "admin_credentials",
                "admin_sessions",
                "admin_login_throttles",
                "admin_login_rate_limits",
            ):
                assert not await connection.scalar(
                    sa.text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.role_table_grants "
                        "WHERE grantee = 'commerce_auth' AND table_name = :table "
                        "AND privilege_type = 'UPDATE')"
                    ),
                    {"table": table},
                )
            allowed = {
                "admin_credentials": {"password_hash", "password_changed_at"},
                "admin_sessions": {"last_seen_at", "revoked_at"},
                "admin_login_throttles": {
                    "failure_count",
                    "window_started_at",
                    "blocked_until",
                    "updated_at",
                },
                "admin_login_rate_limits": {
                    "attempt_count",
                    "window_started_at",
                    "expires_at",
                    "updated_at",
                },
            }
            for table, columns in allowed.items():
                actual_update_columns = set(
                    (
                        await connection.scalars(
                            sa.text("""
                                SELECT column_name
                                FROM information_schema.column_privileges
                                WHERE grantee = 'commerce_auth'
                                  AND table_name = :table
                                  AND privilege_type = 'UPDATE'
                            """),
                            {"table": table},
                        )
                    ).all()
                )
                assert actual_update_columns == columns
                for column in columns:
                    assert await connection.scalar(
                        sa.text(
                            "SELECT has_column_privilege(current_user, :table, :column, 'UPDATE')"
                        ),
                        {"table": table, "column": column},
                    )
                for column in ("user_id", "scope", "key_hash", "created_at"):
                    exists = await connection.scalar(
                        sa.text(
                            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                            "WHERE table_name = :table AND column_name = :column)"
                        ),
                        {"table": table, "column": column},
                    )
                    if exists:
                        assert not await connection.scalar(
                            sa.text(
                                "SELECT has_column_privilege(current_user, :table, "
                                ":column, 'UPDATE')"
                            ),
                            {"table": table, "column": column},
                        )
    finally:
        await engine.dispose()


async def test_email_throttle_is_atomic_under_concurrency() -> None:
    settings = get_settings()
    email = "concurrent-unknown@example.com"

    async def fail_login() -> None:
        async with get_auth_async_session_factory().begin() as session:
            try:
                await AuthenticationService(session, settings).login(
                    email=email, password="incorrect password"
                )
            except (InvalidCredentialsError, LoginRateLimitedError):
                pass

    await asyncio.gather(*(fail_login() for _ in range(settings.admin_login_max_failures)))
    async with get_auth_async_session_factory()() as session:
        throttle = await session.get(AdminLoginThrottle, hash_secret(email))
        assert throttle is not None
        assert throttle.failure_count == settings.admin_login_max_failures
        assert throttle.blocked_until is not None


async def test_shared_limiter_client_hour_global_and_concurrency() -> None:
    from fastapi import Request

    def request(address: str) -> Request:
        return Request({"type": "http", "client": (address, 1234), "headers": []})

    async def attempt(settings: Settings, address: str) -> int | None:
        async with get_auth_async_session_factory().begin() as session:
            return await LoginLimiter(session, settings).check(request(address))

    base: dict[str, object] = {
        "environment": "test",
        "auth_database_url": AUTH_URL,
        "login_client_five_minute_max": 2,
        "login_client_hour_max": 100,
        "login_global_minute_max": 100,
    }
    five = Settings.model_validate(base | {"login_limit_hmac_key": "five-minute-test-key"})
    outcomes = await asyncio.gather(*(attempt(five, "192.0.2.10") for _ in range(3)))
    assert sum(item is None for item in outcomes) == 2
    assert sum(item is not None for item in outcomes) == 1

    hour = Settings.model_validate(
        base
        | {
            "login_client_five_minute_max": 100,
            "login_client_hour_max": 2,
            "login_limit_hmac_key": "hour-test-key",
        }
    )
    hourly = [await attempt(hour, "192.0.2.11") for _ in range(3)]
    assert hourly[0:2] == [None, None]
    assert hourly[2] is not None

    global_settings = Settings.model_validate(
        base
        | {
            "login_client_five_minute_max": 100,
            "login_global_minute_max": 2,
            "login_limit_hmac_key": "global-test-key",
        }
    )
    assert await attempt(global_settings, "192.0.2.12") is None
    assert await attempt(global_settings, "192.0.2.13") is None
    assert await attempt(global_settings, "192.0.2.14") is not None

    async with get_auth_async_session_factory()() as session:
        rows = (await session.scalars(sa.select(AdminLoginRateLimit))).all()
        assert all("192.0.2." not in row.key_hash for row in rows)
        assert all(len(row.key_hash) == 64 for row in rows)
