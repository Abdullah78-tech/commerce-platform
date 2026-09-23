import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app import models  # noqa: F401 -- register all models for metadata comparison
from app.core.config import get_settings, validate_database_url
from app.database.base import Base
from app.database.session import get_async_engine, get_async_session_factory
from app.main import create_application
from app.models.audit_log import AuditLog
from app.models.currency import Currency
from app.models.price_list import PriceList
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_enabled_currency import StoreEnabledCurrency
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.repositories.currency_settings import CurrencySettingsRepository
from app.security.permissions import Permission, StoreRole
from app.security.principal import VerifiedPrincipal, require_verified_principal
from app.services.authorization import AccessDeniedError, AuthorizationService
from app.services.currency_settings import (
    CurrencySettingsAlreadyConfiguredError,
    CurrencySettingsNotConfiguredError,
    CurrencySettingsService,
    CurrencyUnavailableError,
)

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE3B_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3B_RUNTIME_DATABASE_URL", "")

NON_SELECTABLE_CODES = {
    "BOV",
    "CHE",
    "CHW",
    "CLF",
    "COU",
    "MXV",
    "USN",
    "UYI",
    "UYW",
    "XAD",
    "XAG",
    "XAU",
    "XBA",
    "XBB",
    "XBC",
    "XBD",
    "XDR",
    "XPD",
    "XPT",
    "XSU",
    "XTS",
    "XUA",
    "XXX",
}

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 3B PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE3B_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 3B disposable-test opt-in is required")
    expected = os.getenv("PHASE3B_EXPECTED_DATABASE", "")
    if not expected.startswith("phase3b_test_") or not expected.removeprefix("phase3b_test_"):
        raise RuntimeError("Expected database must have a unique phase3b_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 3B test URL", url, role, False)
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
                              AND (c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                                   OR c.relname = 'alembic_version')
                        )
                    """)
                )
                if identity[0] != expected or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing a non-empty or unexpected database")
        finally:
            await engine.dispose()
    if identities[0] != identities[1]:
        raise RuntimeError("Connected database identities differ")


async def metadata_differences(connection: AsyncConnection) -> list[Any]:
    def compare(sync_connection: sa.Connection) -> list[Any]:
        context = MigrationContext.configure(
            sync_connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        return compare_metadata(context, Base.metadata)

    return await connection.run_sync(compare)


@pytest.fixture(scope="module", autouse=True)
def migrated_database() -> Iterator[None]:
    asyncio.run(preflight_disposable_database())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        get_settings.cache_clear()
        get_async_session_factory.cache_clear()
        get_async_engine.cache_clear()
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        command.upgrade(config, "head")
        try:
            yield
        finally:
            get_async_session_factory.cache_clear()
            get_async_engine.cache_clear()
            command.downgrade(config, "base")
            get_settings.cache_clear()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as database_session:
        yield database_session
    await engine.dispose()


async def add_store(session: AsyncSession, slug: str) -> Store:
    store = Store(name=slug.replace("-", " ").title(), slug=slug)
    session.add(store)
    await session.flush()
    return store


async def add_user(session: AsyncSession, email: str) -> User:
    user = User(email=email)
    session.add(user)
    await session.flush()
    return user


async def set_currency_active(code: str, *, active: bool) -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                sa.text("UPDATE currencies SET is_active = :active WHERE code = :code"),
                {"active": active, "code": code},
            )
    finally:
        await engine.dispose()


def add_membership(session: AsyncSession, *, store: Store, user: User, role: StoreRole) -> None:
    session.add(
        StoreMembership(
            store_id=store.id,
            user_id=user.id,
            status="active",
            role=role.value,
        )
    )


async def test_catalog_metadata_schema_and_runtime_grants() -> None:
    migration_engine = create_async_engine(MIGRATION_URL)
    try:
        async with migration_engine.connect() as connection:
            assert await metadata_differences(connection) == []
            catalog_count = await connection.scalar(sa.text("SELECT count(*) FROM currencies"))
            assert catalog_count == 178
            selectable_count = await connection.scalar(
                sa.text("SELECT count(*) FROM currencies WHERE is_storefront_selectable")
            )
            assert selectable_count == 155
            currency_rows = (
                await connection.execute(
                    sa.text(
                        "SELECT code, minor_unit_count FROM currencies "
                        "WHERE code IN ('JPY', 'BHD', 'CLF')"
                    )
                )
            ).mappings()
            units = {str(row["code"]): int(row["minor_unit_count"]) for row in currency_rows}
            assert units == {"JPY": 0, "BHD": 3, "CLF": 4}
            classification_rows = (
                await connection.execute(
                    sa.text("""
                        SELECT code, classification, minor_unit_count,
                               is_storefront_selectable
                        FROM currencies
                        WHERE code IN (
                            'PKR', 'USD', 'GBP', 'EUR', 'AED',
                            'BOV', 'CLF', 'XAD', 'XAU', 'XTS', 'XXX'
                        )
                    """)
                )
            ).mappings()
            classifications = {str(row["code"]): row for row in classification_rows}
            for code in ("PKR", "USD", "GBP", "EUR", "AED"):
                assert classifications[code]["classification"] == "currency"
                assert classifications[code]["is_storefront_selectable"] is True
            assert classifications["BOV"]["classification"] == "fund"
            assert classifications["CLF"]["classification"] == "fund"
            assert classifications["XAD"]["classification"] == "accounting_unit"
            assert classifications["XAU"]["classification"] == "precious_metal"
            assert classifications["XAU"]["minor_unit_count"] is None
            assert classifications["XTS"]["classification"] == "testing"
            assert classifications["XXX"]["classification"] == "no_currency"
            assert all(
                classifications[code]["is_storefront_selectable"] is False
                for code in ("BOV", "CLF", "XAD", "XAU", "XTS", "XXX")
            )
            savepoint = await connection.begin_nested()
            with pytest.raises(IntegrityError):
                await connection.execute(
                    sa.text(
                        "UPDATE currencies SET is_storefront_selectable = true WHERE code = 'BOV'"
                    )
                )
            await savepoint.rollback()
            assert await connection.scalar(
                sa.text("""
                    SELECT has_table_privilege('commerce_runtime', 'currencies', 'SELECT')
                       AND NOT has_table_privilege('commerce_runtime', 'currencies', 'INSERT')
                       AND NOT has_table_privilege('commerce_runtime', 'currencies', 'UPDATE')
                       AND NOT has_table_privilege('commerce_runtime', 'currencies', 'DELETE')
                       AND NOT has_table_privilege(
                           'commerce_runtime', 'alembic_version', 'SELECT'
                       )
                """)
            )
            for table_name in (
                "store_currency_settings",
                "store_enabled_currencies",
                "price_lists",
            ):
                assert await connection.scalar(
                    sa.text("""
                        SELECT has_table_privilege('commerce_runtime', :table_name, 'SELECT')
                           AND has_table_privilege('commerce_runtime', :table_name, 'INSERT')
                           AND NOT has_table_privilege('commerce_runtime', :table_name, 'UPDATE')
                           AND NOT has_table_privilege('commerce_runtime', :table_name, 'DELETE')
                    """),
                    {"table_name": table_name},
                )
    finally:
        await migration_engine.dispose()


async def test_initialization_is_scoped_once_and_audited(session: AsyncSession) -> None:
    store = await add_store(session, "currency-initialization")
    other_store = await add_store(session, "currency-other")
    owner = await add_user(session, "currency-owner@example.com")
    add_membership(session, store=store, user=owner, role=StoreRole.STORE_OWNER)
    add_membership(session, store=other_store, user=owner, role=StoreRole.STORE_OWNER)
    await session.flush()
    authorization = AuthorizationService(session)
    principal = VerifiedPrincipal(user_id=owner.id)
    context = await authorization.authorize_store_access(
        principal=principal,
        store_id=store.id,
        permission=Permission.STORE_SETTINGS_MANAGE,
    )
    other_context = await authorization.authorize_store_access(
        principal=principal,
        store_id=other_store.id,
        permission=Permission.STORE_SETTINGS_READ,
    )
    service = CurrencySettingsService(session)

    with pytest.raises(CurrencyUnavailableError):
        await service.initialize(context=context, currency_code="ZZZ")
    with pytest.raises(CurrencyUnavailableError):
        await service.initialize(context=context, currency_code="usd")

    non_selectable_codes = set(
        await session.scalars(
            sa.select(Currency.code).where(Currency.is_storefront_selectable.is_(False))
        )
    )
    assert non_selectable_codes == NON_SELECTABLE_CODES
    for code in sorted(non_selectable_codes):
        with pytest.raises(CurrencyUnavailableError):
            await service.initialize(context=context, currency_code=code)

    await set_currency_active("EUR", active=False)
    try:
        with pytest.raises(CurrencyUnavailableError):
            await service.initialize(context=context, currency_code="EUR")
    finally:
        await set_currency_active("EUR", active=True)

    configuration = await service.initialize(context=context, currency_code="USD")
    await session.flush()
    assert configuration.settings.store_id == store.id
    assert configuration.settings.configured_by_user_id == owner.id
    assert configuration.default_price_list.store_id == store.id
    assert configuration.default_price_list.currency_code == "USD"
    assert configuration.default_price_list.is_default

    with pytest.raises(CurrencySettingsAlreadyConfiguredError):
        await service.initialize(context=context, currency_code="EUR")
    with pytest.raises(CurrencySettingsNotConfiguredError):
        await service.get_configuration(context=other_context)
    assert await CurrencySettingsRepository(session).get_settings(context=other_context) is None
    assert (
        await session.scalar(
            sa.select(sa.func.count(StoreEnabledCurrency.id)).where(
                StoreEnabledCurrency.store_id == store.id
            )
        )
        == 1
    )
    assert (
        await session.scalar(
            sa.select(sa.func.count(PriceList.id)).where(PriceList.store_id == store.id)
        )
        == 1
    )
    audit = await session.scalar(
        sa.select(AuditLog).where(
            AuditLog.action == "store_currency.initialized",
            AuditLog.store_id == store.id,
        )
    )
    assert audit is not None
    assert audit.actor_user_id == owner.id
    assert audit.authorization_scope == "store"
    assert audit.subject_id == store.id


async def test_admin_api_permissions_search_and_cross_store_isolation() -> None:
    factory = get_async_session_factory()
    async with factory.begin() as setup_session:
        allowed_store = await add_store(setup_session, "currency-api-allowed")
        read_only_store = await add_store(setup_session, "currency-api-read-only")
        denied_store = await add_store(setup_session, "currency-api-denied")
        user = await add_user(setup_session, "currency-api-admin@example.com")
        add_membership(
            setup_session,
            store=allowed_store,
            user=user,
            role=StoreRole.STORE_ADMIN,
        )
        add_membership(
            setup_session,
            store=read_only_store,
            user=user,
            role=StoreRole.VIEWER,
        )

    application = create_application()
    application.dependency_overrides[require_verified_principal] = lambda: VerifiedPrincipal(
        user_id=user.id
    )
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        search = await client.get(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/currencies",
            params={"q": "dollar", "limit": 100},
        )
        assert search.status_code == 200
        search_codes = {item["code"] for item in search.json()["items"]}
        assert "USD" in search_codes
        assert "USN" not in search_codes
        fund_search = await client.get(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/currencies",
            params={"q": "Mvdol"},
        )
        assert fund_search.status_code == 200
        assert fund_search.json() == {"items": []}

        invalid_format = await client.post(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/initialize",
            json={"currency_code": "usd"},
        )
        assert invalid_format.status_code == 422
        invalid_code = await client.post(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/initialize",
            json={"currency_code": "ZZZ"},
        )
        assert invalid_code.status_code == 422
        read_only = await client.post(
            f"/api/v1/admin/stores/{read_only_store.id}/currency-settings/initialize",
            json={"currency_code": "USD"},
        )
        assert read_only.status_code == 403
        cross_store = await client.get(f"/api/v1/admin/stores/{denied_store.id}/currency-settings")
        assert cross_store.status_code == 403

        initialized = await client.post(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/initialize",
            json={"currency_code": "JPY"},
        )
        assert initialized.status_code == 201
        assert initialized.json()["store_id"] == str(allowed_store.id)
        assert initialized.json()["default_currency"]["minor_unit_count"] == 0
        assert initialized.json()["default_currency"]["classification"] == "currency"
        assert initialized.json()["default_currency"]["is_storefront_selectable"] is True
        repeated = await client.post(
            f"/api/v1/admin/stores/{allowed_store.id}/currency-settings/initialize",
            json={"currency_code": "USD"},
        )
        assert repeated.status_code == 409
        current = await client.get(f"/api/v1/admin/stores/{allowed_store.id}/currency-settings")
        assert current.status_code == 200
        assert current.json()["default_currency"]["code"] == "JPY"

    async with factory() as verification_session:
        assert await verification_session.get(StoreCurrencySettings, read_only_store.id) is None
        assert await verification_session.get(StoreCurrencySettings, denied_store.id) is None
        configured = await verification_session.get(StoreCurrencySettings, allowed_store.id)
        assert configured is not None
        assert configured.configured_by_user_id == user.id


async def test_staff_roles_cannot_initialize_currency(session: AsyncSession) -> None:
    store = await add_store(session, "currency-staff-denied")
    staff = await add_user(session, "currency-staff@example.com")
    add_membership(session, store=store, user=staff, role=StoreRole.PRODUCT_MANAGER)
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await AuthorizationService(session).authorize_store_access(
            principal=VerifiedPrincipal(user_id=staff.id),
            store_id=store.id,
            permission=Permission.STORE_SETTINGS_MANAGE,
        )
