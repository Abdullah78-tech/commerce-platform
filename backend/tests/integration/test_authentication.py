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
from sqlalchemy.ext.asyncio import create_async_engine

from app.api.dependencies.authorization import require_store_permission
from app.core.config import get_settings, validate_database_url
from app.database.session import get_async_session_factory
from app.main import create_application
from app.models.admin_credential import AdminCredential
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
    hash_secret,
)

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE2D_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE2D_RUNTIME_DATABASE_URL", "")
ADMIN_EMAIL = "initial-admin@example.com"
ADMIN_PASSWORD = "initial administrator password"
STORE_ADMIN_EMAIL = "store-admin@example.com"
STORE_ADMIN_PASSWORD = "store administrator password"

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 2D PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE2D_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 2D disposable-test opt-in is required")
    expected = os.getenv("PHASE2D_EXPECTED_DATABASE", "")
    if not expected.startswith("phase2d_test_") or not expected.removeprefix("phase2d_test_"):
        raise RuntimeError("Expected database must have a unique phase2d_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 2D test URL", url, role, False)
    migration = make_url(MIGRATION_URL)
    runtime = make_url(RUNTIME_URL)
    if (
        migration.database != expected
        or runtime.database != expected
        or (migration.host, migration.port or 5432) != (runtime.host, runtime.port or 5432)
    ):
        raise RuntimeError("Both URLs must target the expected disposable database")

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
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        get_settings.cache_clear()
        get_async_session_factory.cache_clear()
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        command.upgrade(config, "head")
        try:
            yield
        finally:
            get_async_session_factory.cache_clear()
            command.downgrade(config, "base")
            get_settings.cache_clear()


async def create_initial_data() -> tuple[User, Store, Store]:
    factory = get_async_session_factory()
    async with factory.begin() as session:
        await AuthenticationService(session, get_settings()).bootstrap_initial_super_admin(
            email=ADMIN_EMAIL,
            password=ADMIN_PASSWORD,
        )
    async with factory.begin() as session:
        with pytest.raises(BootstrapNotAllowedError):
            await AuthenticationService(session, get_settings()).bootstrap_initial_super_admin(
                email="second-initial-admin@example.com",
                password=ADMIN_PASSWORD,
            )
    async with factory.begin() as session:
        store_admin = User(email=STORE_ADMIN_EMAIL, status="active")
        allowed_store = Store(name="Allowed Store", slug="auth-allowed")
        denied_store = Store(name="Denied Store", slug="auth-denied")
        session.add_all([store_admin, allowed_store, denied_store])
        await session.flush()
        session.add(
            AdminCredential(
                user_id=store_admin.id,
                password_hash=hash_password(STORE_ADMIN_PASSWORD),
            )
        )
        session.add(
            StoreMembership(
                store_id=allowed_store.id,
                user_id=store_admin.id,
                status="active",
                role="store_admin",
            )
        )
        return store_admin, allowed_store, denied_store


async def set_user_state(user_id: UUID, *, status: str = "active", deleted: bool = False) -> None:
    factory = get_async_session_factory()
    async with factory.begin() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.status = status
        user.deleted_at = datetime.now(UTC) if deleted else None


async def expire_session(token: str) -> None:
    factory = get_async_session_factory()
    async with factory.begin() as session:
        admin_session = await session.scalar(
            sa.select(AdminSession).where(AdminSession.token_hash == hash_secret(token))
        )
        assert admin_session is not None
        admin_session.expires_at = admin_session.created_at + timedelta(microseconds=1)


async def session_is_revoked(token: str) -> bool:
    factory = get_async_session_factory()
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
        assert oversized.status_code == 401

        logged_in = await client.post(
            "/api/v1/admin/auth/login",
            json={"email": STORE_ADMIN_EMAIL, "password": STORE_ADMIN_PASSWORD},
        )
        assert logged_in.status_code == 200
        session_token = client.cookies[SESSION_COOKIE_NAME]
        csrf_token = client.cookies[CSRF_COOKIE_NAME]
        assert session_token not in logged_in.text
        factory = get_async_session_factory()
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
