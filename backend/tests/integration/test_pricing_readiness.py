import asyncio
import io
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from PIL import Image
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app import models  # noqa: F401 -- register all models for metadata comparison
from app.core.config import get_settings, validate_database_url
from app.database.base import Base
from app.models.audit_log import AuditLog
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.store import Store
from app.models.user import User
from app.repositories.catalog import CatalogRepository
from app.schemas.catalog import ProductCreateRequest
from app.schemas.media import GalleryItemInput, ReplaceProductGalleryRequest
from app.schemas.pricing import (
    ReadinessBlockerCode,
    VariantPriceBulkEntry,
    VariantPriceCreateRequest,
    VariantPriceUpdateRequest,
)
from app.schemas.variants import (
    OptionCreateRequest,
    OptionValueCreateRequest,
    VariantArchiveRequest,
    VariantCreateRequest,
    VariantSelectionInput,
    VariantUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, Permission, StoreRole
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.currency_settings import CurrencySettingsService
from app.services.media import MediaService
from app.services.pricing import PricingService
from app.services.readiness import (
    ReadinessBlockedError,
    ReadinessConflictError,
    ReadinessService,
)
from app.services.variants import VariantService

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE3DB_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3DB_RUNTIME_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 3D-B PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE3DB_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 3D-B disposable-test opt-in is required")
    expected = os.getenv("PHASE3DB_EXPECTED_DATABASE", "")
    if not expected.startswith("phase3db_test_") or not expected.removeprefix("phase3db_test_"):
        raise RuntimeError("Expected database must have a unique phase3db_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 3D-B test URL", url, role, False)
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
                occupied = await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname <> 'information_schema' AND left(n.nspname, 3) <> 'pg_'
                          AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                    )
                """)
                )
                if identity[0] != expected or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing a non-empty or unexpected database")
                identities.append(tuple(identity))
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
        get_settings.cache_clear()
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        command.upgrade(config, "head")
        try:
            yield
        finally:
            command.downgrade(config, "base")
            get_settings.cache_clear()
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


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as database_session:
        yield database_session
    await engine.dispose()


async def scalar(url: str, statement: str, parameters: dict[str, Any] | None = None) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(sa.text(statement), parameters or {})
    finally:
        await engine.dispose()


async def expect_integrity(
    session: AsyncSession,
    statement: str,
    parameters: dict[str, Any],
    expected_constraint: str | None = None,
) -> None:
    with pytest.raises(IntegrityError) as error:
        async with session.begin_nested():
            await session.execute(sa.text(statement), parameters)
    if expected_constraint is not None:
        assert expected_constraint in str(error.value.orig)


async def metadata_differences(connection: AsyncConnection) -> list[Any]:
    def compare(sync_connection: sa.Connection) -> list[Any]:
        context = MigrationContext.configure(
            sync_connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        return compare_metadata(context, Base.metadata)

    return await connection.run_sync(compare)


def access_context(
    store: Store,
    user: User,
    *,
    platform: bool = False,
) -> StoreAccessContext:
    return StoreAccessContext(
        store_id=store.id,
        principal_user_id=user.id,
        role=None if platform else StoreRole.STORE_OWNER,
        permissions=frozenset(Permission) if platform else ROLE_PERMISSIONS[StoreRole.STORE_OWNER],
        authorization_scope="platform" if platform else "store",
    )


async def add_store_and_user(
    session: AsyncSession, slug: str
) -> tuple[Store, User, StoreAccessContext]:
    store = Store(name=slug.replace("-", " ").title(), slug=slug)
    user = User(email=f"{slug}-{uuid4()}@example.com")
    session.add_all([store, user])
    await session.flush()
    return store, user, access_context(store, user)


async def add_product_and_default_variant(
    session: AsyncSession,
    context: StoreAccessContext,
    *,
    slug: str,
    sku: str | None = "DEFAULT-1",
) -> tuple[Product, ProductVariant]:
    product = await CatalogService(session).create_product(
        context=context,
        payload=ProductCreateRequest(name=slug.title(), slug=slug),
    )
    variant = await VariantService(session).create_variant(
        context=context,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            sku=sku,
            selections=[],
        ),
    )
    return product, variant


async def add_optioned_product(
    session: AsyncSession,
    context: StoreAccessContext,
    *,
    slug: str,
) -> tuple[Product, ProductVariant, ProductVariant]:
    product = await CatalogService(session).create_product(
        context=context,
        payload=ProductCreateRequest(name=slug.title(), slug=slug),
    )
    service = VariantService(session)
    option = await service.create_option(
        context=context,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=product.version,
            code="color",
            display_name="Color",
        ),
    )
    red = await service.create_value(
        context=context,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="red",
            display_name="Red",
        ),
    )
    blue = await service.create_value(
        context=context,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="blue",
            display_name="Blue",
        ),
    )
    first = await service.create_variant(
        context=context,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            sku=f"{slug.upper()}-RED",
            selections=[VariantSelectionInput(option_id=option.id, value_id=red.id)],
        ),
    )
    second = await service.create_variant(
        context=context,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            sku=f"{slug.upper()}-BLUE",
            selections=[VariantSelectionInput(option_id=option.id, value_id=blue.id)],
        ),
    )
    return product, first, second


async def initialize_currency(
    session: AsyncSession,
    context: StoreAccessContext,
    code: str = "USD",
) -> PriceList:
    configuration = await CurrencySettingsService(session).initialize(
        context=context, currency_code=code
    )
    await session.flush()
    return configuration.default_price_list


async def attach_primary_image(
    session: AsyncSession, context: StoreAccessContext, product: Product
) -> None:
    output = io.BytesIO()
    Image.new("RGB", (2, 2), "blue").save(output, format="PNG")
    media = MediaService(session)
    asset = await media.upload(
        context, filename="primary.png", content_type="image/png", content=output.getvalue()
    )
    await media.replace_product_gallery(
        context,
        product.id,
        ReplaceProductGalleryRequest(
            expected_version=product.version,
            primary_asset_id=asset.id,
            items=[GalleryItemInput(asset_id=asset.id, alt_text="Product image")],
        ),
    )


async def test_schema_grants_ownership_and_currency_minor_units(
    session: AsyncSession,
) -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            assert await metadata_differences(connection) == []
            grants = (
                await connection.execute(
                    sa.text("""
                    SELECT
                        has_table_privilege(
                            'commerce_runtime', 'product_variant_prices', 'SELECT'
                        ),
                        has_table_privilege(
                            'commerce_runtime', 'product_variant_prices', 'INSERT'
                        ),
                        has_table_privilege(
                            'commerce_runtime', 'product_variant_prices', 'UPDATE'
                        ),
                        has_column_privilege(
                            'commerce_runtime', 'product_variant_prices',
                            'amount_minor', 'UPDATE'
                        ),
                        has_column_privilege(
                            'commerce_runtime', 'product_variant_prices', 'store_id', 'UPDATE'
                        ),
                        has_table_privilege(
                            'commerce_runtime', 'product_variant_prices', 'DELETE'
                        ),
                        has_table_privilege(
                            'commerce_runtime', 'product_variant_prices', 'TRUNCATE'
                        ),
                        has_table_privilege(
                            'commerce_auth', 'product_variant_prices', 'SELECT'
                        )
                """)
                )
            ).one()
            assert grants == (True, True, False, True, False, False, False, False)
            assert await connection.scalar(
                sa.text("""
                SELECT tableowner = 'commerce_migration'
                FROM pg_tables
                WHERE schemaname = 'public' AND tablename = 'product_variant_prices'
            """)
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public'
                      AND c.relowner = 'commerce_runtime'::regrole
                )
            """)
            )
            assert not await connection.scalar(
                sa.text("SELECT EXISTS (SELECT 1 FROM pg_class WHERE relkind = 'S')")
            )
    finally:
        await engine.dispose()

    store, user, context = await add_store_and_user(session, "minor-units")
    product, variant = await add_product_and_default_variant(
        session, context, slug="minor-unit-product"
    )
    price_lists: dict[str, PriceList] = {}
    for code in ("JPY", "USD", "BHD", "UYW"):
        price_list = PriceList(
            store_id=store.id,
            currency_code=code,
            status="active",
            is_default=False,
            created_by_user_id=user.id,
        )
        session.add(price_list)
        price_lists[code] = price_list
    await session.flush()
    service = PricingService(session)
    expected_minor_units = {"JPY": 0, "USD": 2, "BHD": 3, "UYW": 4}
    created_views = []
    for code, price_list in price_lists.items():
        view = await service.create_price(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantPriceCreateRequest(
                price_list_id=price_list.id,
                amount_minor=10_001,
            ),
        )
        assert view.currency_code == code
        assert view.currency_minor_unit == expected_minor_units[code]
        assert isinstance(view.price.amount_minor, int)
        created_views.append(view)
    assert created_views
    await expect_integrity(
        session,
        "UPDATE product_variant_prices SET amount_minor = 0 WHERE id = :price_id",
        {"price_id": created_views[0].price.id},
    )


async def test_composite_foreign_keys_reject_cross_store_and_wrong_product(
    session: AsyncSession,
) -> None:
    first_store, _, first_context = await add_store_and_user(session, "price-scope-one")
    second_store, _, second_context = await add_store_and_user(session, "price-scope-two")
    first_list = await initialize_currency(session, first_context)
    second_list = await initialize_currency(session, second_context)
    first_product, first_variant = await add_product_and_default_variant(
        session, first_context, slug="first-price-product"
    )
    same_store_product = await CatalogService(session).create_product(
        context=first_context,
        payload=ProductCreateRequest(
            name="Same-store second product", slug="same-store-second-product"
        ),
    )
    _, second_variant = await add_product_and_default_variant(
        session, second_context, slug="second-price-product"
    )
    statement = """
        INSERT INTO product_variant_prices
            (store_id, product_id, product_variant_id, price_list_id, amount_minor)
        VALUES (:store, :product, :variant, :price_list, 100)
    """
    await expect_integrity(
        session,
        statement,
        {
            "store": first_store.id,
            "product": first_product.id,
            "variant": second_variant.id,
            "price_list": first_list.id,
        },
    )
    await expect_integrity(
        session,
        statement,
        {
            "store": first_store.id,
            "product": first_product.id,
            "variant": first_variant.id,
            "price_list": second_list.id,
        },
    )
    await expect_integrity(
        session,
        statement,
        {
            "store": first_store.id,
            "product": same_store_product.id,
            "variant": first_variant.id,
            "price_list": first_list.id,
        },
        expected_constraint="fk_product_variant_prices_scope_variant",
    )
    with pytest.raises(CatalogNotFoundError):
        await PricingService(session).create_price(
            context=first_context,
            product_id=first_product.id,
            variant_id=second_variant.id,
            payload=VariantPriceCreateRequest(price_list_id=first_list.id, amount_minor=100),
        )
    with pytest.raises(CatalogNotFoundError):
        await PricingService(session).create_price(
            context=first_context,
            product_id=same_store_product.id,
            variant_id=first_variant.id,
            payload=VariantPriceCreateRequest(price_list_id=first_list.id, amount_minor=100),
        )
    assert first_store.id != second_store.id


async def test_bulk_service_invariants_reject_before_mutation(session: AsyncSession) -> None:
    _, _, context = await add_store_and_user(session, "bulk-service-invariants")
    product = await CatalogService(session).create_product(
        context=context,
        payload=ProductCreateRequest(name="Bulk invariants", slug="bulk-invariants"),
    )
    price_list_id = uuid4()
    duplicate = VariantPriceBulkEntry(
        variant_id=uuid4(), price_list_id=price_list_id, amount_minor=100
    )
    invalid_requests = [
        [],
        [
            VariantPriceBulkEntry(
                variant_id=uuid4(),
                price_list_id=price_list_id,
                amount_minor=index + 1,
            )
            for index in range(501)
        ],
        [duplicate, duplicate],
    ]
    service = PricingService(session)
    for entries in invalid_requests:
        with pytest.raises(CatalogValidationError):
            await service.bulk_upsert(
                context=context,
                product_id=product.id,
                entries=entries,
            )
        assert (
            await session.scalar(
                sa.select(sa.func.count(ProductVariantPrice.id)).where(
                    ProductVariantPrice.product_id == product.id
                )
            )
            == 0
        )
        assert (
            await session.scalar(
                sa.select(sa.func.count(AuditLog.id)).where(
                    AuditLog.action == "product_variant_prices.bulk_changed",
                    AuditLog.subject_id == product.id,
                )
            )
            == 0
        )


async def test_versioned_no_op_and_atomic_bulk_pricing(session: AsyncSession) -> None:
    _, _, context = await add_store_and_user(session, "bulk-pricing")
    price_list = await initialize_currency(session, context)
    product, first, second = await add_optioned_product(session, context, slug="bulk-product")
    service = PricingService(session)
    entries = [
        VariantPriceBulkEntry(
            variant_id=first.id,
            price_list_id=price_list.id,
            amount_minor=1_000,
        ),
        VariantPriceBulkEntry(
            variant_id=second.id,
            price_list_id=price_list.id,
            amount_minor=2_000,
        ),
    ]
    views, changed_count = await service.bulk_upsert(
        context=context, product_id=product.id, entries=entries
    )
    assert changed_count == 2
    assert [view.price.version for view in views] == [1, 1]
    audit_count = await session.scalar(
        sa.select(sa.func.count(AuditLog.id)).where(
            AuditLog.action == "product_variant_prices.bulk_changed",
            AuditLog.subject_id == product.id,
        )
    )
    repeated = [entry.model_copy(update={"expected_version": 1}) for entry in entries]
    repeated_views, changed_count = await service.bulk_upsert(
        context=context, product_id=product.id, entries=repeated
    )
    assert changed_count == 0
    assert [view.price.version for view in repeated_views] == [1, 1]
    assert (
        await session.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.action == "product_variant_prices.bulk_changed",
                AuditLog.subject_id == product.id,
            )
        )
        == audit_count
    )
    first_price = repeated_views[0].price
    updated = await service.update_price(
        context=context,
        product_id=product.id,
        variant_id=first.id,
        price_id=first_price.id,
        payload=VariantPriceUpdateRequest(expected_version=1, amount_minor=1_500),
    )
    assert updated.price.version == 2
    update_audits = await session.scalar(
        sa.select(sa.func.count(AuditLog.id)).where(
            AuditLog.action == "product_variant_price.updated",
            AuditLog.subject_id == first_price.id,
        )
    )
    identical = await service.update_price(
        context=context,
        product_id=product.id,
        variant_id=first.id,
        price_id=first_price.id,
        payload=VariantPriceUpdateRequest(expected_version=2, amount_minor=1_500),
    )
    assert identical.price.version == 2
    assert (
        await session.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.action == "product_variant_price.updated",
                AuditLog.subject_id == first_price.id,
            )
        )
        == update_audits
    )
    with pytest.raises(CatalogConflictError):
        await service.update_price(
            context=context,
            product_id=product.id,
            variant_id=first.id,
            price_id=first_price.id,
            payload=VariantPriceUpdateRequest(expected_version=1, amount_minor=9_999),
        )
    with pytest.raises(CatalogConflictError):
        await service.bulk_upsert(
            context=context,
            product_id=product.id,
            entries=[
                VariantPriceBulkEntry(
                    variant_id=first.id,
                    price_list_id=price_list.id,
                    amount_minor=1_600,
                    expected_version=2,
                ),
                VariantPriceBulkEntry(
                    variant_id=second.id,
                    price_list_id=price_list.id,
                    amount_minor=2_100,
                    expected_version=99,
                ),
            ],
        )
    await session.refresh(first_price)
    assert first_price.amount_minor == 1_500


async def test_duplicate_and_archived_pricing_rejections(session: AsyncSession) -> None:
    store, user, context = await add_store_and_user(session, "archived-pricing")
    price_list = await initialize_currency(session, context)
    product, variant = await add_product_and_default_variant(
        session, context, slug="archived-pricing-product"
    )
    service = PricingService(session)
    payload = VariantPriceCreateRequest(price_list_id=price_list.id, amount_minor=100)
    await service.create_price(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        payload=payload,
    )
    with pytest.raises(CatalogConflictError):
        await service.create_price(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=payload,
        )

    now = datetime.now(UTC)
    archived_list = PriceList(
        store_id=store.id,
        currency_code="USD",
        status="archived",
        is_default=False,
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
        archived_at=now,
    )
    session.add(archived_list)
    await session.flush()
    with pytest.raises(CatalogValidationError, match="Archived price lists"):
        await service.create_price(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantPriceCreateRequest(price_list_id=archived_list.id, amount_minor=100),
        )

    variant = await VariantService(session).archive_variant(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantArchiveRequest(
            expected_product_version=product.version,
            expected_variant_version=variant.version,
        ),
    )
    with pytest.raises(CatalogValidationError, match="Archived variants"):
        await service.create_price(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantPriceCreateRequest(price_list_id=price_list.id, amount_minor=100),
        )
    with pytest.raises(ReadinessBlockedError) as archived_activation:
        await ReadinessService(session).activate_variant(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            expected_product_version=product.version,
            expected_variant_version=variant.version,
        )
    assert ReadinessBlockerCode.VARIANT_ARCHIVED in {
        blocker.code for blocker in archived_activation.value.readiness.blockers
    }

    archived_product = await CatalogService(session).create_product(
        context=context,
        payload=ProductCreateRequest(name="Archived product", slug="archived-product"),
    )
    archived_product = await CatalogService(session).archive_product(
        context=context,
        product_id=archived_product.id,
        expected_version=archived_product.version,
    )
    with pytest.raises(CatalogValidationError, match="Archived products"):
        await service.create_price(
            context=context,
            product_id=archived_product.id,
            variant_id=variant.id,
            payload=payload,
        )


async def test_readiness_activation_no_ops_and_platform_audits(session: AsyncSession) -> None:
    store, user, context = await add_store_and_user(session, "activation")
    product, variant = await add_product_and_default_variant(
        session, context, slug="activation-product"
    )
    readiness_service = ReadinessService(session)
    missing_currency = await readiness_service.variant_readiness(
        context=context, product_id=product.id, variant_id=variant.id
    )
    assert ReadinessBlockerCode.STORE_CURRENCY_NOT_INITIALIZED in {
        blocker.code for blocker in missing_currency.blockers
    }
    price_list = await initialize_currency(session, context)
    missing_price = await readiness_service.variant_readiness(
        context=context, product_id=product.id, variant_id=variant.id
    )
    assert ReadinessBlockerCode.DEFAULT_PRICE_MISSING in {
        blocker.code for blocker in missing_price.blockers
    }
    failed_audits = await session.scalar(
        sa.select(sa.func.count(AuditLog.id)).where(
            AuditLog.action == "product_variant.activated",
            AuditLog.subject_id == variant.id,
        )
    )
    with pytest.raises(ReadinessBlockedError):
        await readiness_service.activate_variant(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            expected_product_version=product.version,
            expected_variant_version=variant.version,
        )
    assert variant.status == "draft"
    assert (
        await session.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.action == "product_variant.activated",
                AuditLog.subject_id == variant.id,
            )
        )
        == failed_audits
    )
    await PricingService(session).create_price(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantPriceCreateRequest(price_list_id=price_list.id, amount_minor=12_345),
    )
    ready = await readiness_service.variant_readiness(
        context=context, product_id=product.id, variant_id=variant.id
    )
    assert ready.ready
    with pytest.raises(ReadinessConflictError) as stale_variant:
        await readiness_service.activate_variant(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            expected_product_version=product.version,
            expected_variant_version=variant.version + 1,
        )
    assert [blocker.code for blocker in stale_variant.value.readiness.blockers] == [
        ReadinessBlockerCode.STALE_VERSION
    ]
    platform_context = access_context(store, user, platform=True)
    variant, product_version = await readiness_service.activate_variant(
        context=platform_context,
        product_id=product.id,
        variant_id=variant.id,
        expected_product_version=product.version,
        expected_variant_version=variant.version,
    )
    assert variant.status == "active"
    assert product_version == product.version
    await attach_primary_image(session, platform_context, product)
    product_ready = await readiness_service.product_readiness(
        context=platform_context, product_id=product.id
    )
    assert product_ready.ready
    product = await readiness_service.activate_product(
        context=platform_context,
        product_id=product.id,
        expected_version=product.version,
    )
    assert product.status == "active"
    assert product.published_at is not None
    actions = list(
        await session.scalars(
            sa.select(AuditLog).where(
                AuditLog.subject_id.in_((product.id, variant.id)),
                AuditLog.action.in_(("product.activated", "product_variant.activated")),
            )
        )
    )
    assert {row.action for row in actions} == {
        "product.activated",
        "product_variant.activated",
    }
    assert all(row.authorization_scope == "platform" for row in actions)
    audit_count = len(actions)
    unchanged_variant_version = variant.version
    unchanged_product_version = product.version
    variant, returned_product_version = await readiness_service.activate_variant(
        context=platform_context,
        product_id=product.id,
        variant_id=variant.id,
        expected_product_version=product.version,
        expected_variant_version=variant.version,
    )
    product = await readiness_service.activate_product(
        context=platform_context,
        product_id=product.id,
        expected_version=product.version,
    )
    assert variant.version == unchanged_variant_version
    assert product.version == unchanged_product_version
    assert returned_product_version == unchanged_product_version
    assert (
        await session.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.subject_id.in_((product.id, variant.id)),
                AuditLog.action.in_(("product.activated", "product_variant.activated")),
            )
        )
        == audit_count
    )
    with pytest.raises(ReadinessConflictError) as stale_product:
        await readiness_service.activate_product(
            context=platform_context,
            product_id=product.id,
            expected_version=product.version - 1,
        )
    assert [blocker.code for blocker in stale_product.value.readiness.blockers] == [
        ReadinessBlockerCode.STALE_VERSION
    ]


async def test_active_product_rejects_variant_topology_mutations(
    session: AsyncSession,
) -> None:
    _, _, context = await add_store_and_user(session, "active-product-invariant")
    product, variant = await add_product_and_default_variant(
        session, context, slug="active-invariant-product"
    )
    price_list = await initialize_currency(session, context)
    pricing = PricingService(session)
    price = await pricing.create_price(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantPriceCreateRequest(price_list_id=price_list.id, amount_minor=1_000),
    )
    readiness = ReadinessService(session)
    variant, _ = await readiness.activate_variant(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        expected_product_version=product.version,
        expected_variant_version=variant.version,
    )
    await attach_primary_image(session, context, product)
    product = await readiness.activate_product(
        context=context,
        product_id=product.id,
        expected_version=product.version,
    )
    product_version = product.version
    variant_version = variant.version
    price_version = price.price.version
    forbidden_actions = (
        "product_variant.archived",
        "product_variant.updated",
        "product_option.created",
    )
    initial_failed_audits = await session.scalar(
        sa.select(sa.func.count(AuditLog.id)).where(
            AuditLog.action.in_(forbidden_actions),
        )
    )

    async def assert_active_invariant() -> None:
        await session.refresh(product)
        await session.refresh(variant)
        await session.refresh(price.price)
        assert product.status == "active"
        assert product.version == product_version
        assert variant.status == "active"
        assert variant.version == variant_version
        assert price.price.amount_minor > 0
        assert price.price.version == price_version
        assert (
            await session.scalar(
                sa.select(sa.func.count(AuditLog.id)).where(
                    AuditLog.action.in_(forbidden_actions),
                )
            )
            == initial_failed_audits
        )

    variants = VariantService(session)
    with pytest.raises(CatalogValidationError, match="Only draft products"):
        await variants.archive_variant(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantArchiveRequest(
                expected_product_version=product.version,
                expected_variant_version=variant.version,
            ),
        )
    await assert_active_invariant()

    with pytest.raises(CatalogValidationError, match="Only draft products"):
        await variants.update_variant(
            context=context,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantUpdateRequest(
                expected_product_version=product.version,
                expected_variant_version=variant.version,
                sku="ACTIVE-INVARIANT-UPDATED",
            ),
        )
    await assert_active_invariant()

    with pytest.raises(CatalogValidationError, match="Only draft products"):
        await variants.create_option(
            context=context,
            product_id=product.id,
            payload=OptionCreateRequest(
                expected_product_version=product.version,
                code="late-option",
                display_name="Late option",
            ),
        )
    await assert_active_invariant()

    updated_price = await pricing.update_price(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        price_id=price.price.id,
        payload=VariantPriceUpdateRequest(
            expected_version=price.price.version,
            amount_minor=1_100,
        ),
    )
    assert updated_price.price.version == price_version + 1
    assert updated_price.price.amount_minor == 1_100
    await session.refresh(product)
    await session.refresh(variant)
    assert product.status == "active"
    assert product.version == product_version
    assert variant.status == "active"
    assert variant.version == variant_version
    assert (await readiness.product_readiness(context=context, product_id=product.id)).ready


async def test_archived_incomplete_and_invalid_unit_readiness(session: AsyncSession) -> None:
    _, _, context = await add_store_and_user(session, "readiness-blockers")
    empty_product = await CatalogService(session).create_product(
        context=context,
        payload=ProductCreateRequest(name="Empty", slug="empty-product"),
    )
    empty_readiness = await ReadinessService(session).product_readiness(
        context=context, product_id=empty_product.id
    )
    assert ReadinessBlockerCode.NO_VARIANTS in {
        blocker.code for blocker in empty_readiness.blockers
    }
    with pytest.raises(ReadinessBlockedError) as empty_activation:
        await ReadinessService(session).activate_product(
            context=context,
            product_id=empty_product.id,
            expected_version=empty_product.version,
        )
    assert {
        ReadinessBlockerCode.NO_VARIANTS,
        ReadinessBlockerCode.NO_ACTIVE_SELLABLE_VARIANT,
    } <= {blocker.code for blocker in empty_activation.value.readiness.blockers}

    product, first, _ = await add_optioned_product(session, context, slug="blocked-product")
    await initialize_currency(session, context)
    service = VariantService(session)
    first = await service.archive_variant(
        context=context,
        product_id=product.id,
        variant_id=first.id,
        payload=VariantArchiveRequest(
            expected_product_version=product.version,
            expected_variant_version=first.version,
        ),
    )
    archived = await ReadinessService(session).variant_readiness(
        context=context, product_id=product.id, variant_id=first.id
    )
    assert ReadinessBlockerCode.VARIANT_ARCHIVED in {blocker.code for blocker in archived.blockers}
    await session.commit()

    migration_engine = create_async_engine(MIGRATION_URL)
    try:
        async with migration_engine.begin() as setup_connection:
            setup_session = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                _, _, corruption_context = await add_store_and_user(
                    setup_session, "corruption-readiness"
                )
                corruption_product, _, active_variant = await add_optioned_product(
                    setup_session,
                    corruption_context,
                    slug="corruption-product",
                )
                corruption_price_list = await initialize_currency(setup_session, corruption_context)
                await PricingService(setup_session).create_price(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                    payload=VariantPriceCreateRequest(
                        price_list_id=corruption_price_list.id,
                        amount_minor=100,
                    ),
                )
                await setup_session.flush()
            finally:
                await setup_session.close()
        async with migration_engine.connect() as connection:
            transaction = await connection.begin()
            migration_session = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                selection = (
                    await migration_session.execute(
                        sa.text(
                            "SELECT option_id, value_id FROM product_variant_values "
                            "WHERE variant_id = :variant_id"
                        ),
                        {"variant_id": active_variant.id},
                    )
                ).one()
                await migration_session.execute(
                    sa.text("ALTER TABLE product_options DISABLE TRIGGER USER")
                )
                await migration_session.execute(
                    sa.text(
                        "UPDATE product_options SET status = 'archived', "
                        "archived_at = now(), updated_at = now() WHERE id = :option_id"
                    ),
                    {"option_id": selection.option_id},
                )
                archived_option = await ReadinessService(migration_session).variant_readiness(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                )
                assert ReadinessBlockerCode.OPTION_UNAVAILABLE in {
                    blocker.code for blocker in archived_option.blockers
                }
                await migration_session.execute(
                    sa.text(
                        "UPDATE product_options SET status = 'active', archived_at = NULL, "
                        "updated_at = now() WHERE id = :option_id"
                    ),
                    {"option_id": selection.option_id},
                )
                await migration_session.execute(
                    sa.text("ALTER TABLE product_option_values DISABLE TRIGGER USER")
                )
                await migration_session.execute(
                    sa.text(
                        "UPDATE product_option_values SET status = 'archived', "
                        "archived_at = now(), updated_at = now() WHERE id = :value_id"
                    ),
                    {"value_id": selection.value_id},
                )
                archived_value = await ReadinessService(migration_session).variant_readiness(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                )
                assert ReadinessBlockerCode.OPTION_VALUE_UNAVAILABLE in {
                    blocker.code for blocker in archived_value.blockers
                }
                await migration_session.execute(
                    sa.text(
                        "ALTER TABLE product_variant_prices DROP CONSTRAINT "
                        "ck_product_variant_prices_amount_minor_positive"
                    )
                )
                await migration_session.execute(
                    sa.text(
                        "UPDATE product_variant_prices SET amount_minor = 0 "
                        "WHERE product_variant_id = :variant_id"
                    ),
                    {"variant_id": active_variant.id},
                )
                non_positive = await ReadinessService(migration_session).variant_readiness(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                )
                assert ReadinessBlockerCode.DEFAULT_PRICE_NOT_POSITIVE in {
                    blocker.code for blocker in non_positive.blockers
                }
                await migration_session.execute(
                    sa.text("DELETE FROM product_variant_values WHERE variant_id = :variant_id"),
                    {"variant_id": active_variant.id},
                )
                incomplete = await ReadinessService(migration_session).variant_readiness(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                )
                assert ReadinessBlockerCode.OPTION_SELECTION_INCOMPLETE in {
                    blocker.code for blocker in incomplete.blockers
                }
                await migration_session.execute(
                    sa.text("UPDATE selling_units SET is_active = false WHERE code = :code"),
                    {"code": active_variant.selling_unit_code},
                )
                invalid_unit = await ReadinessService(migration_session).variant_readiness(
                    context=corruption_context,
                    product_id=corruption_product.id,
                    variant_id=active_variant.id,
                )
                assert ReadinessBlockerCode.SELLING_UNIT_INVALID in {
                    blocker.code for blocker in invalid_unit.blockers
                }
            finally:
                await migration_session.close()
                await transaction.rollback()
    finally:
        await migration_engine.dispose()


async def test_cross_store_activation_and_product_lock_serialization(
    session: AsyncSession,
) -> None:
    _, _, first_context = await add_store_and_user(session, "lock-store-one")
    _, _, second_context = await add_store_and_user(session, "lock-store-two")
    price_list = await initialize_currency(session, first_context)
    product, variant = await add_product_and_default_variant(
        session, first_context, slug="locked-product"
    )
    price = await PricingService(session).create_price(
        context=first_context,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantPriceCreateRequest(price_list_id=price_list.id, amount_minor=100),
    )
    with pytest.raises(CatalogNotFoundError):
        await ReadinessService(session).activate_variant(
            context=second_context,
            product_id=product.id,
            variant_id=variant.id,
            expected_product_version=product.version,
            expected_variant_version=variant.version,
        )
    await session.commit()

    first_engine = create_async_engine(RUNTIME_URL)
    second_engine = create_async_engine(RUNTIME_URL)
    first_factory = async_sessionmaker(first_engine, expire_on_commit=False)
    second_factory = async_sessionmaker(second_engine, expire_on_commit=False)
    try:
        async with first_factory() as first_session, first_session.begin():
            first_repository = CatalogRepository(first_session)
            locked = await first_repository.get_product(
                context=first_context, product_id=product.id, for_update=True
            )
            assert locked is not None
            async with second_factory() as second_session:
                await second_session.begin()
                await second_session.execute(sa.text("SET LOCAL lock_timeout = '200ms'"))
                with pytest.raises(DBAPIError):
                    await PricingService(second_session).update_price(
                        context=first_context,
                        product_id=product.id,
                        variant_id=variant.id,
                        price_id=price.price.id,
                        payload=VariantPriceUpdateRequest(
                            expected_version=price.price.version,
                            amount_minor=101,
                        ),
                    )
                await second_session.rollback()
    finally:
        await first_engine.dispose()
        await second_engine.dispose()
