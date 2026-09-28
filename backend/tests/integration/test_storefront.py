"""Phase 3I-A public storefront checks on disposable PostgreSQL 18."""

import asyncio
import hashlib
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings, validate_database_url
from app.database.session import dispose_session_factories, get_storefront_database_session
from app.main import create_application
from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.audit_log import AuditLog
from app.models.category import Category
from app.models.collection import Collection
from app.models.inventory import InventoryLevel, InventoryLocation, InventoryMovement
from app.models.media import MediaAsset, ProductMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_domain import StoreDomain
from app.models.user import User
from app.repositories.storefront import StorefrontRepository
from app.services.media_storage import LocalMediaStorage
from app.services.storefront import StorefrontNotFoundError, StorefrontService
from app.services.storefront_domain import ResolvedStorefront

MIGRATION_URL = os.getenv("PHASE3I_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3I_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3I_AUTH_DATABASE_URL", "")
STOREFRONT_URL = os.getenv("PHASE3I_STOREFRONT_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3I_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL, STOREFRONT_URL)),
    reason="requires a newly named disposable Phase 3I PostgreSQL 18 database",
)


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


async def _preflight() -> None:
    if os.getenv("PHASE3I_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3I disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3i_test_"):
        raise RuntimeError("Use a newly named phase3i_test_ database")
    identities: list[tuple[object, ...]] = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
        (STOREFRONT_URL, "commerce_storefront_app"),
    ):
        validate_database_url("Phase 3I test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3I database")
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
        raise RuntimeError("Phase 3I database identities differ")


@pytest.fixture(scope="module")
def migrated_database() -> Iterator[None]:
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("AUTH_DATABASE_URL", AUTH_URL)
        environment.setenv("STOREFRONT_DATABASE_URL", STOREFRONT_URL)
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        environment.setenv(
            "COMMERCE_TRUSTED_HOSTS",
            '["electronics.example.com","furniture.example.com",'
            '"internal.example.com","unknown.example.com","unverified.example.com",'
            '"suspended.example.com","deleted-store.example.com",'
            '"deleted-domain.example.com","pagination.example.com",'
            '"pagination-alt.example.com","testserver"]',
        )
        environment.setenv("COMMERCE_TRUSTED_PROXY_ADDRESSES", '["127.0.0.1"]')
        get_settings.cache_clear()
        command.upgrade(_config(), "head")
        try:
            yield
        finally:
            command.downgrade(_config(), "base")
            get_settings.cache_clear()


@pytest.fixture
async def session_factory(
    migrated_database: None,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(RUNTIME_URL)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def _add_public_product(
    session: AsyncSession,
    *,
    store: Store,
    actor: User,
    price_list: PriceList,
    slug: str,
    amount: int,
    ready_media: bool = True,
    priced: bool = True,
    active: bool = True,
) -> tuple[Product, ProductVariant, MediaAsset | None]:
    product = Product(
        store_id=store.id,
        name=slug.replace("-", " ").title(),
        slug=slug,
        short_description=f"Searchable {slug}",
    )
    session.add(product)
    await session.flush()
    if active:
        product.status = "active"
        product.published_at = datetime.now(UTC)
    variant = ProductVariant(
        store_id=store.id,
        product_id=product.id,
        combination_key="",
        status="active" if active else "draft",
    )
    session.add(variant)
    await session.flush()
    if priced:
        session.add(
            ProductVariantPrice(
                store_id=store.id,
                product_id=product.id,
                product_variant_id=variant.id,
                price_list_id=price_list.id,
                amount_minor=amount,
            )
        )
    asset = None
    if ready_media:
        key = f"{uuid4().hex}/{uuid4().hex}.png"
        asset = MediaAsset(
            store_id=store.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=key,
        )
        session.add(asset)
        await session.flush()
        asset.status = "ready"
        asset.ready_at = datetime.now(UTC)
        asset.checksum_sha256 = "a" * 64
        asset.mime_type = "image/png"
        asset.byte_size = 10
        asset.width = 10
        asset.height = 10
        session.add(
            ProductMediaAssignment(
                store_id=store.id,
                product_id=product.id,
                asset_id=asset.id,
                sort_position=0,
                is_primary=True,
                alt_text=f"{product.name} image",
            )
        )
    await session.flush()
    return product, variant, asset


async def _seed(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[ResolvedStorefront, ResolvedStorefront, dict[str, UUID]]:
    async with factory.begin() as session:
        actor = User(email=f"storefront-{uuid4()}@example.com")
        first = Store(name="Electronics", slug=f"electronics-{uuid4().hex}")
        second = Store(name="Furniture", slug=f"furniture-{uuid4().hex}")
        suspended = Store(name="Suspended", slug=f"suspended-{uuid4().hex}", status="suspended")
        deleted = Store(name="Deleted", slug=f"deleted-{uuid4().hex}")
        session.add_all([actor, first, second, suspended, deleted])
        await session.flush()
        deleted.deleted_at = datetime.now(UTC)
        domains = [
            StoreDomain(
                store_id=first.id,
                hostname="electronics.example.com",
                is_primary=True,
            ),
            StoreDomain(
                store_id=second.id,
                hostname="furniture.example.com",
                is_primary=True,
            ),
            StoreDomain(
                store_id=suspended.id,
                hostname="suspended.example.com",
                is_primary=True,
            ),
            StoreDomain(
                store_id=first.id,
                hostname="unverified.example.com",
                is_primary=False,
            ),
            StoreDomain(
                store_id=deleted.id,
                hostname="deleted-store.example.com",
                is_primary=True,
            ),
            StoreDomain(
                store_id=first.id,
                hostname="deleted-domain.example.com",
                is_primary=False,
            ),
        ]
        session.add_all(domains)
        await session.flush()
        for domain in (*domains[:3], domains[4], domains[5]):
            domain.verified_at = datetime.now(UTC)
        domains[5].deleted_at = datetime.now(UTC)
        lists: dict[UUID, PriceList] = {}
        for store in (first, second):
            session.add(
                StoreCurrencySettings(
                    store_id=store.id,
                    default_currency_code="USD",
                    configured_by_user_id=actor.id,
                )
            )
            price_list = PriceList(
                store_id=store.id,
                currency_code="USD",
                is_default=True,
                created_by_user_id=actor.id,
            )
            session.add(price_list)
            lists[store.id] = price_list
        await session.flush()
        public, public_variant, public_asset = await _add_public_product(
            session,
            store=first,
            actor=actor,
            price_list=lists[first.id],
            slug="public-camera",
            amount=129900,
        )
        missing_file_asset = MediaAsset(
            store_id=first.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
        )
        archived_asset = MediaAsset(
            store_id=first.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
        )
        session.add_all([missing_file_asset, archived_asset])
        await session.flush()
        missing_file_asset.status = "ready"
        missing_file_asset.ready_at = datetime.now(UTC)
        missing_file_asset.checksum_sha256 = "b" * 64
        missing_file_asset.mime_type = "image/png"
        missing_file_asset.byte_size = 10
        missing_file_asset.width = 10
        missing_file_asset.height = 10
        archived_asset.status = "archived"
        archived_asset.archived_at = datetime.now(UTC)
        session.add_all(
            [
                ProductMediaAssignment(
                    store_id=first.id,
                    product_id=public.id,
                    asset_id=missing_file_asset.id,
                    sort_position=1,
                    is_primary=False,
                    alt_text="Missing file",
                ),
                ProductMediaAssignment(
                    store_id=first.id,
                    product_id=public.id,
                    asset_id=archived_asset.id,
                    sort_position=2,
                    is_primary=False,
                    alt_text="Archived file",
                ),
            ]
        )
        related, _related_variant, _ = await _add_public_product(
            session,
            store=first,
            actor=actor,
            price_list=lists[first.id],
            slug="related-camera",
            amount=99900,
        )
        no_price, _no_price_variant, no_price_asset = await _add_public_product(
            session,
            store=first,
            actor=actor,
            price_list=lists[first.id],
            slug="missing-price",
            amount=1,
            priced=False,
        )
        no_media, _no_media_variant, _ = await _add_public_product(
            session,
            store=first,
            actor=actor,
            price_list=lists[first.id],
            slug="missing-media",
            amount=1,
            ready_media=False,
        )
        processing_asset = MediaAsset(
            store_id=first.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
        )
        session.add(processing_asset)
        await session.flush()
        session.add(
            ProductMediaAssignment(
                store_id=first.id,
                product_id=no_media.id,
                asset_id=processing_asset.id,
                sort_position=0,
                is_primary=True,
                alt_text="Processing image",
            )
        )
        draft, _draft_variant, _ = await _add_public_product(
            session,
            store=first,
            actor=actor,
            price_list=lists[first.id],
            slug="draft-camera",
            amount=1,
            active=False,
        )
        foreign, _foreign_variant, foreign_asset = await _add_public_product(
            session,
            store=second,
            actor=actor,
            price_list=lists[second.id],
            slug="foreign-sofa",
            amount=50000,
        )
        category = Category(store_id=first.id, name="Cameras", slug="cameras", status="active")
        collection = Collection(
            store_id=first.id,
            name="Featured",
            slug="featured",
            status="active",
        )
        foreign_category = Category(
            store_id=second.id, name="Furniture", slug="furniture", status="active"
        )
        foreign_collection = Collection(
            store_id=second.id,
            name="Living Room",
            slug="living-room",
            status="active",
        )
        foreign_attribute = AttributeDefinition(
            store_id=second.id,
            code="material",
            name="Material",
            data_type="short_text",
            created_by_user_id=actor.id,
        )
        session.add_all(
            [category, collection, foreign_category, foreign_collection, foreign_attribute]
        )
        await session.flush()
        session.add(
            CategoryAttributeAssignment(
                store_id=second.id,
                category_id=foreign_category.id,
                attribute_definition_id=foreign_attribute.id,
                filterable=True,
            )
        )
        typed_values: list[tuple[str, str, object]] = [
            ("short-spec", "short_text", "cotton"),
            ("long-spec", "long_text", "durable weather resistant"),
            ("integer-spec", "integer", 42),
            ("decimal-spec", "decimal", Decimal("12.500000")),
            ("boolean-spec", "boolean", True),
            ("date-spec", "date", date(2026, 1, 2)),
        ]
        for position, (code, data_type, value) in enumerate(typed_values):
            definition = AttributeDefinition(
                store_id=first.id,
                code=code,
                name=code.replace("-", " ").title(),
                data_type=data_type,
                created_by_user_id=actor.id,
            )
            session.add(definition)
            await session.flush()
            session.add(
                CategoryAttributeAssignment(
                    store_id=first.id,
                    category_id=category.id,
                    attribute_definition_id=definition.id,
                    filterable=True,
                    sort_position=position,
                )
            )
            value_fields = {f"{data_type}_value": value}
            session.add(
                ProductAttributeValue(
                    store_id=first.id,
                    product_id=public.id,
                    attribute_definition_id=definition.id,
                    value_type=data_type,
                    **value_fields,
                )
            )
        for position, data_type in enumerate(("single_choice", "multiple_choice"), start=10):
            definition = AttributeDefinition(
                store_id=first.id,
                code=data_type.replace("_", "-"),
                name=data_type.replace("_", " ").title(),
                data_type=data_type,
                created_by_user_id=actor.id,
            )
            session.add(definition)
            await session.flush()
            choice = AttributeChoice(
                store_id=first.id,
                attribute_definition_id=definition.id,
                choice_type=data_type,
                code="selected",
                label="Selected",
            )
            session.add(choice)
            await session.flush()
            session.add_all(
                [
                    CategoryAttributeAssignment(
                        store_id=first.id,
                        category_id=category.id,
                        attribute_definition_id=definition.id,
                        filterable=True,
                        sort_position=position,
                    ),
                    ProductAttributeValue(
                        store_id=first.id,
                        product_id=public.id,
                        attribute_definition_id=definition.id,
                        value_type=data_type,
                        choice_id=choice.id,
                    ),
                ]
            )
        for product in (public, related, no_price, no_media, draft):
            session.add_all(
                [
                    ProductCategoryAssignment(
                        store_id=first.id,
                        product_id=product.id,
                        category_id=category.id,
                        assigned_by_user_id=actor.id,
                    ),
                    ProductCollectionAssignment(
                        store_id=first.id,
                        product_id=product.id,
                        collection_id=collection.id,
                        assigned_by_user_id=actor.id,
                    ),
                ]
            )
        location = InventoryLocation(store_id=first.id, code="MAIN", name="Main")
        session.add(location)
        await session.flush()
        level = InventoryLevel(
            store_id=first.id,
            location_id=location.id,
            product_id=public.id,
            variant_id=public_variant.id,
        )
        session.add(level)
        await session.flush()
        level.on_hand_quantity = 3
        level.version = 2
        session.add(
            InventoryMovement(
                store_id=first.id,
                location_id=location.id,
                product_id=public.id,
                variant_id=public_variant.id,
                inventory_level_id=level.id,
                movement_type="adjustment",
                quantity_delta=3,
                resulting_on_hand_quantity=3,
                resulting_level_version=2,
                reason_code="opening_stock",
                actor_user_id=actor.id,
            )
        )
        await session.flush()
        assert public_asset is not None and foreign_asset is not None
        assert no_price_asset is not None
        ids = {
            "public_product": public.id,
            "foreign_product": foreign.id,
            "public_asset": public_asset.id,
            "foreign_asset": foreign_asset.id,
            "no_price_asset": no_price_asset.id,
            "processing_asset": processing_asset.id,
            "missing_file_asset": missing_file_asset.id,
            "archived_asset": archived_asset.id,
            "category": category.id,
            "collection": collection.id,
        }
    return (
        ResolvedStorefront(
            first.id,
            first.name,
            first.slug,
            "electronics.example.com",
            "electronics.example.com",
        ),
        ResolvedStorefront(
            second.id,
            second.name,
            second.slug,
            "furniture.example.com",
            "furniture.example.com",
        ),
        ids,
    )


async def _seed_pagination_catalog(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[ResolvedStorefront, list[str]]:
    async with factory.begin() as session:
        actor = User(email=f"pagination-{uuid4()}@example.com")
        store = Store(name="Pagination Store", slug=f"pagination-{uuid4().hex}")
        session.add_all([actor, store])
        await session.flush()
        session.add(
            StoreCurrencySettings(
                store_id=store.id,
                default_currency_code="USD",
                configured_by_user_id=actor.id,
            )
        )
        price_list = PriceList(
            store_id=store.id,
            currency_code="USD",
            is_default=True,
            created_by_user_id=actor.id,
        )
        session.add(price_list)
        await session.flush()
        primary_domain = StoreDomain(
            store_id=store.id,
            hostname="pagination.example.com",
            is_primary=True,
            verified_at=datetime.now(UTC),
        )
        alternate_domain = StoreDomain(
            store_id=store.id,
            hostname="pagination-alt.example.com",
            is_primary=False,
            verified_at=datetime.now(UTC),
        )
        session.add_all([primary_domain, alternate_domain])
        specifications = [
            ("mixed-alpha", "Alpha", 1000),
            ("mixed-alpha-two", "alpha", 1000),
            ("unicode-aether", "Äther", 2000),
            ("unicode-strasse", "Straße", 2000),
            ("equal-name-one", "Same", 3000),
            ("equal-name-two", "SAME", 3000),
            ("plain-description", "Description Match", 4000),
        ]
        products: list[Product] = []
        for slug, name, amount in specifications:
            product, _variant, _asset = await _add_public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_list,
                slug=slug,
                amount=amount,
            )
            product.name = name
            products.append(product)
        shared_publication = datetime.now(UTC)
        for product in products:
            product.published_at = shared_publication
        described = products[-1]
        session.add(
            ProductDescription(
                store_id=store.id,
                product_id=described.id,
                document={"type": "doc", "content": []},
                plain_text="Ultraviolet telescope safe searchable prose",
            )
        )
        await session.flush()
        slugs = [product.slug for product in products]
    return (
        ResolvedStorefront(
            store.id,
            store.name,
            store.slug,
            "pagination.example.com",
            "pagination.example.com",
        ),
        slugs,
    )


async def test_domain_resolution_publication_store_isolation_and_no_audits(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first, second, ids = await _seed(session_factory)
    media_content = b"phase-3i-public-media"
    monkeypatch.setenv("COMMERCE_MEDIA_LOCAL_ROOT", str(tmp_path / "storefront-media"))
    get_settings.cache_clear()
    async with session_factory.begin() as session:
        public_asset = await session.get(MediaAsset, ids["public_asset"])
        assert public_asset is not None and public_asset.store_id == first.store_id
        public_asset.byte_size = len(media_content)
        public_asset.checksum_sha256 = hashlib.sha256(media_content).hexdigest()
        LocalMediaStorage(get_settings()).write(public_asset.storage_key, media_content)
        repository = StorefrontRepository(session)
        assert len(await repository.resolve_domain("electronics.example.com")) == 1
        assert await repository.resolve_domain("unknown.example.com") == []
        assert await repository.resolve_domain("unverified.example.com") == []
        assert await repository.resolve_domain("suspended.example.com") == []
        assert await repository.resolve_domain("deleted-store.example.com") == []
        assert await repository.resolve_domain("deleted-domain.example.com") == []
        before_audits = await session.scalar(sa.select(sa.func.count(AuditLog.id)))
        service = StorefrontService(session)
        page = await service.products(
            first,
            limit=20,
            cursor=None,
            sort="newest",
            search="camera",
            category="cameras",
            collection="featured",
            minimum_price=90000,
            maximum_price=130000,
            available_only=False,
            attribute_filters=[],
        )
        assert {item.slug for item in page.items} == {"public-camera", "related-camera"}
        assert all(item.price.currency_code == "USD" for item in page.items)
        assert all(
            item.primary_image.url.startswith("/api/v1/storefront/media/") for item in page.items
        )
        public = next(item for item in page.items if item.slug == "public-camera")
        assert public.availability == "in_stock"
        assert "foreign-sofa" not in {item.slug for item in page.items}
        assert "missing-price" not in {item.slug for item in page.items}
        assert "missing-media" not in {item.slug for item in page.items}
        assert "draft-camera" not in {item.slug for item in page.items}
        assert (await service.category(first, "cameras")).product_count == 2
        assert (await service.collection(first, "featured")).product_count == 2
        with pytest.raises(StorefrontNotFoundError):
            await service.category(first, "furniture")
        with pytest.raises(StorefrontNotFoundError):
            await service.collection(first, "living-room")
        assert await repository.attribute_definition(first.store_id, "material") is None
        detail = await service.product(first, "public-camera")
        assert {item.slug for item in detail.related_products} >= {"related-camera"}
        assert detail.variants[0].availability == "in_stock"
        with pytest.raises(StorefrontNotFoundError):
            await service.product(first, "foreign-sofa")
        with pytest.raises(StorefrontNotFoundError):
            await service.product(second, "public-camera")
        first_currency = await repository.currency(first.store_id)
        second_currency = await repository.currency(second.store_id)
        assert first_currency is not None and second_currency is not None
        assert (
            await repository.public_media_asset(
                first.store_id, first_currency.price_list_id, ids["foreign_asset"]
            )
            is None
        )
        assert (
            await repository.public_media_asset(
                second.store_id, second_currency.price_list_id, ids["public_asset"]
            )
            is None
        )
        assert (
            await repository.public_media_asset(
                first.store_id, first_currency.price_list_id, ids["no_price_asset"]
            )
            is None
        )
        assert (
            await repository.public_media_asset(
                first.store_id, first_currency.price_list_id, ids["processing_asset"]
            )
            is None
        )
        after_audits = await session.scalar(sa.select(sa.func.count(AuditLog.id)))
        assert after_audits == before_audits
        before_public_counts = (
            await session.execute(
                sa.text("""
                SELECT
                    (SELECT count(*) FROM products),
                    (SELECT count(*) FROM product_variants),
                    (SELECT count(*) FROM media_assets),
                    (SELECT count(*) FROM audit_logs),
                    (SELECT coalesce(sum(version), 0) FROM products)
                """)
            )
        ).one()

    application = create_application()
    trusted_transport = ASGITransport(
        app=application,
        raise_app_exceptions=False,
        client=("127.0.0.1", 47001),
    )
    async with AsyncClient(
        transport=trusted_transport,
        base_url="https://electronics.example.com",
    ) as client:
        configuration = await client.get("/api/v1/storefront")
        assert configuration.status_code == 200
        assert configuration.headers["cache-control"].startswith("public,")
        assert configuration.headers["vary"] == "Host, Forwarded, X-Forwarded-Host"
        assert configuration.headers["x-content-type-options"] == "nosniff"
        assert configuration.headers["content-security-policy"] == (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        assert "store_id" not in configuration.text
        assert "database" not in configuration.text.casefold()

        weak = await client.get(
            "/api/v1/storefront",
            headers={"If-None-Match": f"W/{configuration.headers['etag']}"},
        )
        wildcard = await client.get("/api/v1/storefront", headers={"If-None-Match": "*"})
        assert weak.status_code == wildcard.status_code == 304

        products = await client.get(
            "/api/v1/storefront/products",
            params={
                "category": "cameras",
                "collection": "featured",
                "minimum_price": 90000,
                "maximum_price": 130000,
                "available_only": "true",
            },
        )
        assert products.status_code == 200
        assert [item["slug"] for item in products.json()["items"]] == ["public-camera"]
        typed_filters = (
            "short-spec:cotton",
            "long-spec:durable weather resistant",
            "integer-spec:42",
            "decimal-spec:12.5",
            "boolean-spec:true",
            "date-spec:2026-01-02",
            "single-choice:selected",
            "multiple-choice:selected",
        )
        for attribute_filter in typed_filters:
            filtered = await client.get(
                "/api/v1/storefront/products",
                params={"attribute": attribute_filter},
            )
            assert filtered.status_code == 200
            assert [item["slug"] for item in filtered.json()["items"]] == ["public-camera"]
        cross_store_attribute = await client.get(
            "/api/v1/storefront/products", params={"attribute": "material:any"}
        )
        assert cross_store_attribute.status_code == 422
        detail = await client.get("/api/v1/storefront/products/public-camera")
        assert detail.status_code == 200
        variant_id = detail.json()["variants"][0]["id"]
        variant = await client.get(
            f"/api/v1/storefront/products/public-camera/variants/{variant_id}"
        )
        assert variant.status_code == 200
        assert "on_hand_quantity" not in variant.text

        media = await client.get(f"/api/v1/storefront/media/{ids['public_asset']}")
        assert media.status_code == 200
        assert media.content == media_content
        assert "storage_key" not in media.text
        for denied_asset in (
            ids["foreign_asset"],
            ids["no_price_asset"],
            ids["processing_asset"],
            ids["missing_file_asset"],
            ids["archived_asset"],
            uuid4(),
        ):
            denied = await client.get(f"/api/v1/storefront/media/{denied_asset}")
            assert denied.status_code == 404
            assert denied.headers["cache-control"] == "no-store"
            assert "storage_key" not in denied.text
            assert str(tmp_path) not in denied.text

        failures = [
            await client.get("/api/v1/storefront/products?limit=0"),
            await client.get("/api/v1/storefront/products/not valid"),
            await client.get("/api/v1/storefront/products/public-camera/variants/not-a-uuid"),
            await client.get("/api/v1/storefront/not-a-route"),
            await client.post("/api/v1/storefront"),
        ]
        assert [response.status_code for response in failures] == [422, 422, 422, 404, 405]
        for response in failures:
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["content-security-policy"] == (
                "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            )

        duplicate_host = await client.get(
            "/api/v1/storefront",
            headers=[
                ("Host", "electronics.example.com"),
                ("Host", "furniture.example.com"),
            ],
        )
        assert duplicate_host.status_code == 404
        malformed_host = await client.get(
            "/api/v1/storefront", headers={"Host": "bad host.example.com"}
        )
        assert malformed_host.status_code in {400, 404}
        assert malformed_host.headers["cache-control"] == "no-store"

        forwarded = await client.get(
            "https://internal.example.com/api/v1/storefront",
            headers={
                "Forwarded": "for=192.0.2.5;proto=https;host=electronics.example.com",
                "X-Forwarded-Host": "electronics.example.com",
            },
        )
        assert forwarded.status_code == 200
        disagreement = await client.get(
            "https://internal.example.com/api/v1/storefront",
            headers={
                "Forwarded": "for=192.0.2.5;host=electronics.example.com",
                "X-Forwarded-Host": "furniture.example.com",
            },
        )
        assert disagreement.status_code == 404

        for hostname in (
            "unknown.example.com",
            "unverified.example.com",
            "suspended.example.com",
            "deleted-store.example.com",
            "deleted-domain.example.com",
        ):
            unavailable = await client.get(
                "https://unknown.example.com/api/v1/storefront",
                headers={"Host": hostname},
            )
            assert unavailable.status_code == 404
            assert unavailable.json() == {"detail": {"code": "storefront_not_found"}}
            assert unavailable.headers["cache-control"] == "no-store"

    untrusted_transport = ASGITransport(
        app=application,
        raise_app_exceptions=False,
        client=("203.0.113.10", 47002),
    )
    async with AsyncClient(
        transport=untrusted_transport,
        base_url="https://electronics.example.com",
    ) as client:
        ignored = await client.get(
            "/api/v1/storefront",
            headers={"X-Forwarded-Host": "unknown.example.com"},
        )
        assert ignored.status_code == 200

    async with session_factory.begin() as session:
        assert await session.scalar(sa.select(sa.func.count(AuditLog.id))) == before_audits
        after_public_counts = (
            await session.execute(
                sa.text("""
                SELECT
                    (SELECT count(*) FROM products),
                    (SELECT count(*) FROM product_variants),
                    (SELECT count(*) FROM media_assets),
                    (SELECT count(*) FROM audit_logs),
                    (SELECT coalesce(sum(version), 0) FROM products)
                """)
            )
        ).one()
        assert after_public_counts == before_public_counts
    await dispose_session_factories()


async def test_indexed_search_database_cursors_and_parent_category_isolation(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, expected_slugs = await _seed_pagination_catalog(session_factory)
    expected_by_sort: dict[str, list[str]] = {}
    async with session_factory.begin() as session:
        service = StorefrontService(session)
        for sort in ("newest", "name", "price_asc", "price_desc"):
            complete = await service.products(
                context,
                limit=50,
                cursor=None,
                sort=sort,
                search=None,
                category=None,
                collection=None,
                minimum_price=None,
                maximum_price=None,
                available_only=False,
                attribute_filters=[],
            )
            expected = [item.slug for item in complete.items]
            expected_by_sort[sort] = expected
            assert set(expected) == set(expected_slugs)
            cursor: str | None = None
            paged: list[str] = []
            while True:
                page = await service.products(
                    context,
                    limit=2,
                    cursor=cursor,
                    sort=sort,
                    search=None,
                    category=None,
                    collection=None,
                    minimum_price=None,
                    maximum_price=None,
                    available_only=False,
                    attribute_filters=[],
                )
                paged.extend(item.slug for item in page.items)
                if page.next_cursor is None:
                    break
                cursor = page.next_cursor
            assert paged == expected
            assert len(paged) == len(set(paged)) == len(expected_slugs)

        first_name_page = await service.products(
            context,
            limit=2,
            cursor=None,
            sort="name",
            search=None,
            category=None,
            collection=None,
            minimum_price=None,
            maximum_price=None,
            available_only=False,
            attribute_filters=[],
        )
        assert first_name_page.next_cursor is not None
        cursor_value, cursor_id = service._decode_cursor(
            first_name_page.next_cursor, "product:name"
        ) or ("", UUID(int=0))
        database_value = await session.scalar(
            sa.select(sa.func.lower(Product.name)).where(Product.id == cursor_id)
        )
        assert cursor_value == database_value

        with pytest.raises(ValueError, match="Invalid cursor"):
            await service.products(
                context,
                limit=2,
                cursor=StorefrontService._encode_cursor("product:name", "alpha", uuid4()),
                sort="newest",
                search=None,
                category=None,
                collection=None,
                minimum_price=None,
                maximum_price=None,
                available_only=False,
                attribute_filters=[],
            )
        with pytest.raises(ValueError, match="Invalid cursor"):
            await service.products(
                context,
                limit=2,
                cursor="malformed!",
                sort="name",
                search=None,
                category=None,
                collection=None,
                minimum_price=None,
                maximum_price=None,
                available_only=False,
                attribute_filters=[],
            )

        description_match = await service.products(
            context,
            limit=20,
            cursor=None,
            sort="name",
            search="ultraviolet telescope",
            category=None,
            collection=None,
            minimum_price=None,
            maximum_price=None,
            available_only=False,
            attribute_filters=[],
        )
        assert [item.slug for item in description_match.items] == ["plain-description"]
        literal_wildcards = await service.products(
            context,
            limit=20,
            cursor=None,
            sort="name",
            search="%_\\",
            category=None,
            collection=None,
            minimum_price=None,
            maximum_price=None,
            available_only=False,
            attribute_filters=[],
        )
        assert literal_wildcards.items == []

        await session.execute(sa.text("SET LOCAL enable_seqscan = off"))
        plan = await session.scalar(
            sa.text("""
            EXPLAIN (FORMAT JSON)
            SELECT id AS product_id
            FROM products
            WHERE search_vector @@ plainto_tsquery('simple', :query)
            UNION ALL
            SELECT product_id
            FROM product_descriptions
            WHERE search_vector @@ plainto_tsquery('simple', :query)
            """),
            {"query": "ultraviolet"},
        )
        rendered_plan = str(plan)
        assert "ix_products_search_vector" in rendered_plan
        assert "ix_product_descriptions_search_vector" in rendered_plan
        scoped_plan = await session.scalar(
            sa.text("""
            EXPLAIN (FORMAT JSON)
            SELECT id AS product_id
            FROM products
            WHERE store_id = :store_id
              AND search_vector @@ plainto_tsquery('simple', :query)
            UNION ALL
            SELECT product_id
            FROM product_descriptions
            WHERE store_id = :store_id
              AND search_vector @@ plainto_tsquery('simple', :query)
            """),
            {"store_id": context.store_id, "query": "ultraviolet"},
        )
        rendered_scoped_plan = str(scoped_plan)
        assert "Seq Scan" not in rendered_scoped_plan
        assert "store_id" in rendered_scoped_plan
        assert any(
            index_name in rendered_scoped_plan
            for index_name in (
                "ix_products_search_vector",
                "ix_products_store_name_id",
                "ix_products_store_status_id",
            )
        )
        assert any(
            index_name in rendered_scoped_plan
            for index_name in (
                "ix_product_descriptions_search_vector",
                "pk_product_descriptions",
            )
        )

        other_store = Store(name="Other Parent Store", slug=f"other-parent-{uuid4().hex}")
        session.add(other_store)
        await session.flush()
        archived_parent = Category(
            store_id=context.store_id,
            name="Archived Parent",
            slug="archived-parent",
            status="active",
        )
        deleted_parent = Category(
            store_id=context.store_id,
            name="Deleted Parent",
            slug="deleted-parent",
            status="active",
        )
        foreign_parent = Category(
            store_id=other_store.id,
            name="Foreign Parent",
            slug="foreign-parent",
            status="active",
        )
        session.add_all([archived_parent, deleted_parent, foreign_parent])
        await session.flush()
        archived_parent.status = "archived"
        archived_parent.archived_at = datetime.now(UTC)
        deleted_parent.deleted_at = datetime.now(UTC)
        archived_child = Category(
            store_id=context.store_id,
            parent_id=archived_parent.id,
            name="Archived Child",
            slug="archived-child",
            status="active",
        )
        deleted_child = Category(
            store_id=context.store_id,
            parent_id=deleted_parent.id,
            name="Deleted Child",
            slug="deleted-child",
            status="active",
        )
        session.add_all([archived_child, deleted_child])
        await session.flush()

        repository = StorefrontRepository(session)
        archived_result = await repository.category(context.store_id, "archived-child")
        deleted_result = await repository.category(context.store_id, "deleted-child")
        assert archived_result is not None and archived_result[1] is None
        assert deleted_result is not None and deleted_result[1] is None
        listed = await repository.categories(context.store_id, cursor=None, limit=50)
        parent_by_slug = {category.slug: parent for category, parent in listed}
        assert parent_by_slug["archived-child"] is None
        assert parent_by_slug["deleted-child"] is None

        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    Category(
                        store_id=context.store_id,
                        parent_id=foreign_parent.id,
                        name="Invalid Cross Store Child",
                        slug="invalid-cross-store-child",
                        status="active",
                    )
                )
                await session.flush()

    application = create_application()
    transport = ASGITransport(
        app=application,
        raise_app_exceptions=False,
        client=("127.0.0.1", 47003),
    )
    async with AsyncClient(
        transport=transport,
        base_url="https://pagination.example.com",
    ) as client:
        for sort, expected in expected_by_sort.items():
            cursor = None
            paged: list[str] = []
            while True:
                parameters = {"sort": sort, "limit": "2"}
                if cursor is not None:
                    parameters["cursor"] = cursor
                response = await client.get("/api/v1/storefront/products", params=parameters)
                assert response.status_code == 200
                payload = response.json()
                paged.extend(item["slug"] for item in payload["items"])
                cursor = payload["next_cursor"]
                if cursor is None:
                    break
            assert paged == expected

        searched = await client.get(
            "/api/v1/storefront/products",
            params={"search": "ultraviolet telescope", "sort": "name"},
        )
        assert searched.status_code == 200
        assert [item["slug"] for item in searched.json()["items"]] == ["plain-description"]
        price_filtered = await client.get(
            "/api/v1/storefront/products",
            params={"minimum_price": 2000, "maximum_price": 3000, "sort": "price_asc"},
        )
        assert price_filtered.status_code == 200
        assert {item["price"]["amount_minor"] for item in price_filtered.json()["items"]} == {
            2000,
            3000,
        }
        unavailable = await client.get(
            "/api/v1/storefront/products", params={"available_only": "true"}
        )
        assert unavailable.status_code == 200
        assert unavailable.json()["items"] == []
        malformed_cursor = await client.get(
            "/api/v1/storefront/products", params={"cursor": "bad!", "sort": "name"}
        )
        assert malformed_cursor.status_code == 422
        assert malformed_cursor.headers["cache-control"] == "no-store"

        primary = await client.get("/api/v1/storefront/products")
        alternate = await client.get(
            "https://pagination-alt.example.com/api/v1/storefront/products"
        )
        assert primary.status_code == alternate.status_code == 200
        assert primary.content == alternate.content
        assert primary.headers["etag"] != alternate.headers["etag"]
    await dispose_session_factories()


async def test_search_migration_metadata_grants_and_ownership(
    migrated_database: None,
) -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            assert await connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
                "0016"
            )
            generated = (
                await connection.execute(
                    sa.text("""
                    SELECT table_name, column_name, is_generated, generation_expression
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND (table_name, column_name) IN (
                        ('products', 'search_vector'),
                        ('product_descriptions', 'search_vector')
                      )
                    ORDER BY table_name
                    """)
                )
            ).all()
            assert len(generated) == 2
            assert all(row.is_generated == "ALWAYS" for row in generated)
            assert all("to_tsvector" in row.generation_expression for row in generated)
            indexes = {
                row.indexname: row.indexdef
                for row in (
                    await connection.execute(
                        sa.text("""
                        SELECT indexname, indexdef
                        FROM pg_indexes
                        WHERE schemaname = 'public'
                          AND indexname IN (
                            'ix_products_search_vector',
                            'ix_product_descriptions_search_vector'
                          )
                        """)
                    )
                ).all()
            }
            assert set(indexes) == {
                "ix_products_search_vector",
                "ix_product_descriptions_search_vector",
            }
            assert all("USING gin" in definition for definition in indexes.values())
            for table in ("products", "product_descriptions"):
                assert (
                    await connection.scalar(
                        sa.text(
                            "SELECT pg_get_userbyid(relowner) FROM pg_class WHERE relname=:table"
                        ),
                        {"table": table},
                    )
                    == "commerce_migration"
                )
                assert await connection.scalar(
                    sa.text("SELECT has_table_privilege('commerce_runtime', :table, 'SELECT')"),
                    {"table": table},
                )
                assert not await connection.scalar(
                    sa.text("SELECT has_table_privilege('commerce_auth', :table, 'SELECT')"),
                    {"table": table},
                )
                assert await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_storefront_app', :table, 'SELECT')"
                    ),
                    {"table": table},
                )
                assert not await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.role_table_grants
                        WHERE grantee = 'PUBLIC'
                          AND table_schema = 'public'
                          AND table_name = :table
                    )
                    """),
                    {"table": table},
                )
    finally:
        await engine.dispose()


async def test_storefront_transaction_is_database_enforced_read_only(
    migrated_database: None,
) -> None:
    observed = False
    async for session in get_storefront_database_session():
        assert await session.scalar(sa.text("SHOW transaction_read_only")) == "on"
        observed = True
    assert observed


async def test_existing_role_boundary_and_ownership_are_unchanged(
    migrated_database: None,
) -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    sa.text("""
                    SELECT tablename, tableowner
                    FROM pg_tables
                    WHERE schemaname = 'public'
                    ORDER BY tablename
                    """)
                )
            ).all()
            assert rows and all(owner == "commerce_migration" for _table, owner in rows)
            assert not await connection.scalar(
                sa.text("SELECT has_schema_privilege('commerce_runtime', 'public', 'CREATE')")
            )
            assert not await connection.scalar(
                sa.text("SELECT has_schema_privilege('commerce_auth', 'public', 'CREATE')")
            )
            assert not await connection.scalar(
                sa.text(
                    "SELECT has_schema_privilege('commerce_storefront_app', 'public', 'CREATE')"
                )
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.role_table_grants
                    WHERE grantee = 'commerce_auth'
                      AND table_schema = 'public'
                      AND table_name IN (
                          'stores', 'store_domains', 'store_currency_settings',
                          'currencies', 'price_lists', 'categories', 'collections',
                          'products', 'product_variants', 'product_variant_prices',
                          'media_assets', 'product_media_assignments',
                          'variant_media_assignments', 'inventory_locations',
                          'inventory_levels', 'attribute_definitions', 'attribute_choices',
                          'product_attribute_values'
                      )
                )
                """)
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.role_table_grants
                    WHERE grantee = 'PUBLIC' AND table_schema = 'public'
                )
                """)
            )
            assert not await connection.scalar(
                sa.text("""
                SELECT rolbypassrls OR rolcreaterole OR rolsuper
                FROM pg_roles WHERE rolname = 'commerce_runtime'
                """)
            )
    finally:
        await engine.dispose()
