"""Phase 4B storefront presentation checks on disposable PostgreSQL 18."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings, validate_database_url
from app.database.session import dispose_session_factories
from app.main import create_application
from app.models.audit_log import AuditLog
from app.models.category import Category
from app.models.collection import Collection
from app.models.media import MediaAsset, ProductMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_domain import StoreDomain
from app.models.storefront_configuration import (
    StorefrontConfiguration,
    StorefrontConfigurationRevision,
    StorefrontRevisionReference,
)
from app.models.user import User
from app.schemas.storefront_admin import (
    BrandingConfiguration,
    HomepageConfiguration,
    ThemeConfiguration,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission, StoreRole, permissions_for_role
from app.services.storefront_configuration import (
    StorefrontConfigurationConflictError,
    StorefrontConfigurationService,
    StorefrontConfigurationValidationError,
)

MIGRATION_URL = os.getenv("PHASE4B_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE4B_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE4B_AUTH_DATABASE_URL", "")
STOREFRONT_URL = os.getenv("PHASE4B_STOREFRONT_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE4B_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL, STOREFRONT_URL)),
    reason="requires a newly named disposable Phase 4B PostgreSQL 18 database",
)


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


async def _preflight() -> None:
    if os.getenv("PHASE4B_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 4B disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase4b_test_"):
        raise RuntimeError("Use a newly named phase4b_test_ database")
    identities: list[tuple[object, ...]] = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
        (STOREFRONT_URL, "commerce_storefront_app"),
    ):
        validate_database_url("Phase 4B test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 4B database")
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
                    sa.text(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM pg_class object
                            JOIN pg_namespace namespace ON namespace.oid=object.relnamespace
                            WHERE namespace.nspname='public'
                              AND object.relkind IN ('r','p','v','m','f','S')
                        )
                        """
                    )
                )
                if identity[0] != EXPECTED_DATABASE or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing an existing or unexpected database")
                if identity[3] < 180000:
                    raise RuntimeError("PostgreSQL 18 is required")
                identities.append(tuple(identity))
        finally:
            await engine.dispose()
    if any(identity != identities[0] for identity in identities[1:]):
        raise RuntimeError("Phase 4B database identities differ")


@pytest.fixture(scope="module")
def migrated_database() -> Iterator[None]:
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("AUTH_DATABASE_URL", AUTH_URL)
        environment.setenv("STOREFRONT_DATABASE_URL", STOREFRONT_URL)
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        environment.setenv("COMMERCE_TRUSTED_HOSTS", '["phase4b.example.com","testserver"]')
        get_settings.cache_clear()
        command.upgrade(_config(), "head")
        try:
            yield
        finally:
            asyncio.run(dispose_session_factories())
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


def _theme(preset: str, primary: str = "#1D4ED8") -> ThemeConfiguration:
    return ThemeConfiguration.model_validate(
        {
            "preset": preset,
            "palette": {
                "background": "#FFFFFF",
                "surface": "#F3F4F6",
                "text": "#111827",
                "muted_text": "#4B5563",
                "primary": primary,
                "primary_text": "#FFFFFF",
                "border": "#D1D5DB",
            },
            "typography": "modern",
            "button_style": "solid",
            "corner_radius": "subtle",
            "spacing_density": "comfortable",
            "product_card_style": "bordered",
            "header_style": "minimal",
            "footer_style": "columns",
        }
    )


async def _seed(
    factory: async_sessionmaker[AsyncSession],
    hostname: str = "phase4b.example.com",
) -> tuple[StoreAccessContext, StoreAccessContext, MediaAsset, MediaAsset]:
    async with factory.begin() as session:
        actor = User(email=f"phase4b-{uuid4()}@example.com")
        store = Store(name="Phase 4B Store", slug=f"phase4b-{uuid4().hex}")
        foreign_store = Store(name="Foreign Store", slug=f"foreign-{uuid4().hex}")
        session.add_all([actor, store, foreign_store])
        await session.flush()
        session.add_all(
            [
                StoreCurrencySettings(
                    store_id=store.id,
                    default_currency_code="USD",
                    configured_by_user_id=actor.id,
                ),
                PriceList(
                    store_id=store.id,
                    currency_code="USD",
                    is_default=True,
                    created_by_user_id=actor.id,
                ),
            ]
        )
        domain = StoreDomain(
            store_id=store.id,
            hostname=hostname,
            is_primary=True,
        )
        media = MediaAsset(
            store_id=store.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
        )
        foreign_media = MediaAsset(
            store_id=foreign_store.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
        )
        session.add_all([domain, media, foreign_media])
        await session.flush()
        domain.verified_at = domain.created_at
        for item, checksum in ((media, "e" * 64), (foreign_media, "f" * 64)):
            item.status = "ready"
            item.ready_at = item.created_at
            item.checksum_sha256 = checksum
            item.mime_type = "image/png"
            item.byte_size = 100
            item.width = 100
            item.height = 100
    permissions = frozenset(Permission)
    return (
        StoreAccessContext(store.id, actor.id, None, permissions, "platform"),
        StoreAccessContext(foreign_store.id, actor.id, None, permissions, "platform"),
        media,
        foreign_media,
    )


async def _audit_count(factory: async_sessionmaker[AsyncSession], store_id: object) -> int:
    async with factory() as session:
        return int(
            await session.scalar(
                sa.select(sa.func.count(AuditLog.id)).where(AuditLog.store_id == store_id)
            )
            or 0
        )


async def _seed_reference_matrix(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[
    StoreAccessContext,
    StoreAccessContext,
    Mapping[str, Mapping[str, MediaAsset | Product | Category | Collection]],
]:
    context, foreign_context, ready_media, foreign_media = await _seed(
        factory, f"phase4b-{uuid4().hex}.example.com"
    )
    async with factory.begin() as session:
        actor = await session.get(User, context.principal_user_id)
        store = await session.get(Store, context.store_id)
        foreign_store = await session.get(Store, foreign_context.store_id)
        assert actor is not None and store is not None and foreign_store is not None
        price_list = await session.scalar(
            sa.select(PriceList).where(PriceList.store_id == context.store_id)
        )
        assert price_list is not None

        media: dict[str, MediaAsset] = {
            "ready": ready_media,
            "foreign": foreign_media,
            "processing": MediaAsset(
                store_id=store.id,
                created_by_user_id=actor.id,
                storage_provider="local",
                storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
            ),
            "failed": MediaAsset(
                store_id=store.id,
                created_by_user_id=actor.id,
                storage_provider="local",
                storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
            ),
            "archived": MediaAsset(
                store_id=store.id,
                created_by_user_id=actor.id,
                storage_provider="local",
                storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
            ),
        }
        categories: dict[str, Category] = {
            "valid": Category(
                store_id=store.id,
                name="Valid category",
                slug=f"valid-{uuid4().hex}",
                status="active",
            ),
            "inactive": Category(
                store_id=store.id, name="Draft category", slug=f"draft-{uuid4().hex}"
            ),
            "deleted": Category(
                store_id=store.id,
                name="Deleted category",
                slug=f"deleted-{uuid4().hex}",
                status="active",
            ),
            "foreign": Category(
                store_id=foreign_store.id,
                name="Foreign category",
                slug=f"foreign-{uuid4().hex}",
                status="active",
            ),
        }
        collections: dict[str, Collection] = {
            "valid": Collection(
                store_id=store.id,
                name="Valid collection",
                slug=f"valid-{uuid4().hex}",
                status="active",
            ),
            "inactive": Collection(
                store_id=store.id, name="Draft collection", slug=f"draft-{uuid4().hex}"
            ),
            "deleted": Collection(
                store_id=store.id,
                name="Deleted collection",
                slug=f"deleted-{uuid4().hex}",
                status="active",
            ),
            "foreign": Collection(
                store_id=foreign_store.id,
                name="Foreign collection",
                slug=f"foreign-{uuid4().hex}",
                status="active",
            ),
        }
        session.add_all([*media.values(), *categories.values(), *collections.values()])
        await session.flush()
        media["failed"].status = "failed"
        media["failed"].failed_at = media["failed"].created_at
        media["failed"].failure_code = "invalid_image"
        media["archived"].status = "archived"
        media["archived"].archived_at = media["archived"].created_at
        categories["deleted"].deleted_at = categories["deleted"].created_at
        collections["deleted"].deleted_at = collections["deleted"].created_at

        async def product(
            label: str,
            *,
            product_store: Store = store,
            active: bool = True,
            priced: bool = True,
            primary_media: bool = True,
        ) -> Product:
            row = Product(
                store_id=product_store.id,
                name=label,
                slug=f"{label.casefold().replace(' ', '-')}-{uuid4().hex}",
            )
            session.add(row)
            await session.flush()
            if active:
                row.status = "active"
                row.published_at = row.created_at
            variant = ProductVariant(
                store_id=product_store.id,
                product_id=row.id,
                combination_key="",
                status="active" if active else "draft",
            )
            session.add(variant)
            await session.flush()
            if product_store.id == store.id and priced:
                session.add(
                    ProductVariantPrice(
                        store_id=store.id,
                        product_id=row.id,
                        product_variant_id=variant.id,
                        price_list_id=price_list.id,
                        amount_minor=1000,
                    )
                )
            if product_store.id == store.id and primary_media:
                session.add(
                    ProductMediaAssignment(
                        store_id=store.id,
                        product_id=row.id,
                        asset_id=ready_media.id,
                        sort_position=0,
                        is_primary=True,
                        alt_text=f"{label} view",
                    )
                )
            return row

        products = {
            "valid": await product("Valid product"),
            "draft": await product("Draft product", active=False),
            "unpublished": await product("Unpublished product", active=False),
            "unpriced": await product("Unpriced product", priced=False),
            "no_primary_media": await product("No primary media", primary_media=False),
            "foreign": await product("Foreign product", product_store=foreign_store),
        }
        await session.flush()
    return (
        context,
        foreign_context,
        {
            "media": media,
            "categories": categories,
            "collections": collections,
            "products": products,
        },
    )


async def test_editor_context_is_store_scoped_bounded_and_publicly_eligible(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, foreign_context, resources = await _seed_reference_matrix(session_factory)
    async with session_factory() as session:
        response = await StorefrontConfigurationService(session).editor_context(context)
        assert response.store_name == "Phase 4B Store"
        assert response.authorization_scope == "platform"
        assert response.role is None
        assert response.can_manage is True
        service = StorefrontConfigurationService(session)
        selected_ids = {
            "media": resources["media"]["ready"].id,
            "product": resources["products"]["valid"].id,
            "category": resources["categories"]["valid"].id,
            "collection": resources["collections"]["valid"].id,
        }
        pages = {
            kind: await service.editor_resources(
                context,
                resource_type=kind,
                limit=50,
                search=None,
                cursor=None,
                selected=[selected_ids[kind]],
            )
            for kind in ("media", "product", "category", "collection")
        }
        assert [item.id for item in pages["media"].items] == [resources["media"]["ready"].id]
        assert [item.id for item in pages["product"].items] == [resources["products"]["valid"].id]
        assert [item.id for item in pages["category"].items] == [
            resources["categories"]["valid"].id
        ]
        assert [item.id for item in pages["collection"].items] == [
            resources["collections"]["valid"].id
        ]
        assert [item.id for item in pages["media"].selected] == [resources["media"]["ready"].id]

        foreign = await service.editor_resources(
            foreign_context,
            resource_type="media",
            limit=50,
            search=None,
            cursor=None,
            selected=[resources["media"]["ready"].id],
        )
        assert resources["media"]["ready"].id not in {item.id for item in foreign.items}
        assert foreign.selected == []


async def test_editor_resource_search_pages_past_one_hundred_and_binds_cursors_to_store(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, foreign_context, _ = await _seed_reference_matrix(session_factory)
    async with session_factory.begin() as session:
        session.add_all(
            Category(
                store_id=context.store_id,
                name=f"Paged Category {index:03d}",
                slug=f"paged-category-{index:03d}",
                status="active",
            )
            for index in range(105)
        )
    identifiers: list[UUID] = []
    cursor = None
    async with session_factory() as session:
        service = StorefrontConfigurationService(session)
        while True:
            page = await service.editor_resources(
                context,
                resource_type="category",
                limit=17,
                search="Paged Category",
                cursor=cursor,
                selected=[],
            )
            identifiers.extend(item.id for item in page.items)
            cursor = page.next_cursor
            if cursor is None:
                break
        assert len(identifiers) == 105
        assert len(set(identifiers)) == 105
        first = await service.editor_resources(
            context,
            resource_type="category",
            limit=10,
            search="Paged Category",
            cursor=None,
            selected=[],
        )
        assert first.next_cursor is not None
        repeated = await service.editor_resources(
            context,
            resource_type="category",
            limit=10,
            search="Paged Category",
            cursor=None,
            selected=[identifiers[-1]],
        )
        assert repeated.next_cursor == first.next_cursor
        assert [item.id for item in repeated.selected] == [identifiers[-1]]
        assert identifiers[-1] not in {item.id for item in repeated.items}
        with pytest.raises(StorefrontConfigurationValidationError, match="cursor"):
            await service.editor_resources(
                context,
                resource_type="category",
                limit=10,
                search="Paged Category",
                cursor="not-a-valid-cursor",
                selected=[],
            )
        with pytest.raises(StorefrontConfigurationValidationError, match="cursor"):
            await service.editor_resources(
                foreign_context,
                resource_type="category",
                limit=10,
                search="Paged Category",
                cursor=first.next_cursor,
                selected=[],
            )


def _homepage_for_reference(target_type: str, identifier: object) -> HomepageConfiguration:
    if target_type == "media":
        section = {
            "type": "hero",
            "key": "hero",
            "title": "Hero",
            "media_asset_id": identifier,
            "media_alt_text": "A safe configured image",
        }
    else:
        section_type = {
            "product": "featured_products",
            "category": "featured_categories",
            "collection": "featured_collections",
        }[target_type]
        section = {
            "type": section_type,
            "key": f"featured-{target_type}",
            "title": "Featured",
            f"{target_type}_ids": [identifier],
        }
    return HomepageConfiguration.model_validate({"sections": [section]})


@pytest.mark.parametrize(
    ("target_type", "state"),
    [
        ("media", "foreign"),
        ("product", "foreign"),
        ("category", "foreign"),
        ("collection", "foreign"),
        ("media", "processing"),
        ("media", "failed"),
        ("media", "archived"),
        ("category", "inactive"),
        ("category", "deleted"),
        ("collection", "inactive"),
        ("collection", "deleted"),
        ("product", "draft"),
        ("product", "unpublished"),
        ("product", "unpriced"),
        ("product", "no_primary_media"),
    ],
)
async def test_unavailable_and_cross_store_references_fail_closed(
    session_factory: async_sessionmaker[AsyncSession], target_type: str, state: str
) -> None:
    context, _, resources = await _seed_reference_matrix(session_factory)
    group = resources[
        {
            "media": "media",
            "product": "products",
            "category": "categories",
            "collection": "collections",
        }[target_type]
    ]
    identifier = group[state].id
    async with session_factory.begin() as session:
        with pytest.raises(StorefrontConfigurationValidationError):
            await StorefrontConfigurationService(session).replace_section(
                context,
                expected_version=0,
                section="homepage",
                value=_homepage_for_reference(target_type, identifier),
            )
    assert await _audit_count(session_factory, context.store_id) == 0


async def test_missing_media_fails_and_every_valid_reference_type_publishes(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _, resources = await _seed_reference_matrix(session_factory)
    async with session_factory.begin() as session:
        with pytest.raises(StorefrontConfigurationValidationError):
            await StorefrontConfigurationService(session).replace_section(
                context,
                expected_version=0,
                section="homepage",
                value=_homepage_for_reference("media", uuid4()),
            )
    media = resources["media"]["ready"]
    product = resources["products"]["valid"]
    category = resources["categories"]["valid"]
    collection = resources["collections"]["valid"]
    homepage = HomepageConfiguration.model_validate(
        {
            "sections": [
                {
                    "type": "hero",
                    "key": "hero",
                    "title": "Hero",
                    "media_asset_id": media.id,
                    "decorative": True,
                },
                {
                    "type": "featured_products",
                    "key": "products",
                    "title": "Products",
                    "product_ids": [product.id],
                },
                {
                    "type": "featured_categories",
                    "key": "categories",
                    "title": "Categories",
                    "category_ids": [category.id],
                },
                {
                    "type": "featured_collections",
                    "key": "collections",
                    "title": "Collections",
                    "collection_ids": [collection.id],
                },
            ]
        }
    )
    async with session_factory.begin() as session:
        draft = await StorefrontConfigurationService(session).replace_section(
            context, expected_version=0, section="homepage", value=homepage
        )
        assert draft.version == 1
    async with session_factory.begin() as session:
        published = await StorefrontConfigurationService(session).publish(context, 1)
        assert published.version == 2
        projection = await StorefrontConfigurationService(session).preview(context, 2)
        assert projection.homepage[0].content["decorative"] is True
        assert projection.homepage[0].content["media_alt_text"] is None
        assert "media_asset_id" not in projection.homepage[0].content


async def test_draft_publish_noop_cross_store_and_etag_isolation(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _, media, foreign_media = await _seed(session_factory)
    branding = BrandingConfiguration(
        display_name="Published Store",
        tagline="Safe and considered",
        logo_asset_id=media.id,
    )
    async with session_factory.begin() as session:
        initial = await StorefrontConfigurationService(session).draft(context)
        assert initial.version == 0
        updated = await StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=0,
            section="branding",
            value=branding,
        )
        assert updated.version == 1
    assert await _audit_count(session_factory, context.store_id) == 1
    async with session_factory() as session:
        before_noop = (
            await session.scalar(
                sa.select(sa.func.count(StorefrontConfigurationRevision.id)).where(
                    StorefrontConfigurationRevision.store_id == context.store_id
                )
            ),
            await session.scalar(
                sa.select(sa.func.count(StorefrontRevisionReference.id)).where(
                    StorefrontRevisionReference.store_id == context.store_id
                )
            ),
        )

    async with session_factory.begin() as session:
        no_op = await StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=1,
            section="branding",
            value=branding,
        )
        assert no_op.version == 1
    assert await _audit_count(session_factory, context.store_id) == 1
    async with session_factory() as session:
        after_noop = (
            await session.scalar(
                sa.select(sa.func.count(StorefrontConfigurationRevision.id)).where(
                    StorefrontConfigurationRevision.store_id == context.store_id
                )
            ),
            await session.scalar(
                sa.select(sa.func.count(StorefrontRevisionReference.id)).where(
                    StorefrontRevisionReference.store_id == context.store_id
                )
            ),
        )
    assert after_noop == before_noop

    async with session_factory.begin() as session:
        with pytest.raises(StorefrontConfigurationValidationError):
            await StorefrontConfigurationService(session).replace_section(
                context,
                expected_version=1,
                section="branding",
                value=BrandingConfiguration(
                    display_name="Foreign",
                    logo_asset_id=foreign_media.id,
                ),
            )
    assert await _audit_count(session_factory, context.store_id) == 1

    async with session_factory.begin() as session:
        published = await StorefrontConfigurationService(session).publish(context, 1)
        assert published.version == 2
    application = create_application()
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://testserver"
    ) as client:
        first = await client.get("/api/v1/storefront", headers={"Host": "phase4b.example.com"})
        assert first.status_code == 200
        first_etag = first.headers["etag"]
        body = first.json()
        assert body["presentation"]["branding"]["display_name"] == "Published Store"
        assert "logo_asset_id" not in str(body)
        assert "version" not in str(body)

        async with session_factory.begin() as session:
            draft = await StorefrontConfigurationService(session).replace_section(
                context,
                expected_version=2,
                section="theme",
                value=_theme("furniture", "#1F4D2E"),
            )
            assert draft.version == 3
        unchanged = await client.get("/api/v1/storefront", headers={"Host": "phase4b.example.com"})
        assert unchanged.headers["etag"] == first_etag
        assert unchanged.json()["presentation"]["theme"]["preset"] == "electronics"

        async with session_factory.begin() as session:
            with pytest.raises(StorefrontConfigurationConflictError):
                await StorefrontConfigurationService(session).publish(context, 2)
            republished = await StorefrontConfigurationService(session).publish(context, 3)
            assert republished.version == 4
        changed = await client.get("/api/v1/storefront", headers={"Host": "phase4b.example.com"})
        assert changed.headers["etag"] != first_etag
        assert changed.json()["presentation"]["theme"]["preset"] == "furniture"
    await dispose_session_factories()


async def _configuration_snapshot(
    factory: async_sessionmaker[AsyncSession], store_id: object
) -> tuple[object, ...]:
    async with factory() as session:
        configuration = await session.scalar(
            sa.select(StorefrontConfiguration).where(StorefrontConfiguration.store_id == store_id)
        )
        return (
            await session.scalar(
                sa.select(sa.func.count(StorefrontConfigurationRevision.id)).where(
                    StorefrontConfigurationRevision.store_id == store_id
                )
            ),
            await session.scalar(
                sa.select(sa.func.count(StorefrontRevisionReference.id)).where(
                    StorefrontRevisionReference.store_id == store_id
                )
            ),
            await session.scalar(
                sa.select(sa.func.count(AuditLog.id)).where(AuditLog.store_id == store_id)
            ),
            None if configuration is None else configuration.draft_revision_id,
            None if configuration is None else configuration.published_revision_id,
            None if configuration is None else configuration.version,
        )


async def test_history_and_configuration_pointer_guards(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _, resources = await _seed_reference_matrix(session_factory)
    media = resources["media"]["ready"]
    async with session_factory.begin() as session:
        await StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=0,
            section="homepage",
            value=_homepage_for_reference("media", media.id),
        )
    async with session_factory.begin() as session:
        await StorefrontConfigurationService(session).publish(context, 1)
    async with session_factory.begin() as session:
        await StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=2,
            section="theme",
            value=_theme("furniture", "#1F4D2E"),
        )
    async with session_factory() as session:
        revisions = list(
            await session.scalars(
                sa.select(StorefrontConfigurationRevision)
                .where(StorefrontConfigurationRevision.store_id == context.store_id)
                .order_by(StorefrontConfigurationRevision.revision_number)
            )
        )
        reference_id = await session.scalar(
            sa.select(StorefrontRevisionReference.id).where(
                StorefrontRevisionReference.store_id == context.store_id
            )
        )
    assert len(revisions) == 2 and reference_id is not None

    for statement, parameters in (
        (
            "UPDATE storefront_configuration_revisions SET branding=branding WHERE id=:id",
            {"id": revisions[0].id},
        ),
        (
            "DELETE FROM storefront_revision_references WHERE id=:id",
            {"id": reference_id},
        ),
        (
            "UPDATE storefront_configurations SET draft_revision_id=:revision "
            "WHERE store_id=:store",
            {"revision": revisions[0].id, "store": context.store_id},
        ),
        (
            "UPDATE storefront_configurations SET published_revision_id=NULL, "
            "published_at=NULL, published_by_user_id=NULL WHERE store_id=:store",
            {"store": context.store_id},
        ),
    ):
        engine = create_async_engine(MIGRATION_URL)
        try:
            with pytest.raises(DBAPIError):
                async with engine.begin() as connection:
                    await connection.execute(sa.text(statement), parameters)
        finally:
            await engine.dispose()

    async with session_factory.begin() as session:
        await StorefrontConfigurationService(session).publish(context, 3)
    engine = create_async_engine(MIGRATION_URL)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(
                    sa.text(
                        "UPDATE storefront_configurations SET published_revision_id=:revision "
                        "WHERE store_id=:store"
                    ),
                    {"revision": revisions[0].id, "store": context.store_id},
                )
    finally:
        await engine.dispose()


async def test_post_mutation_failures_roll_back_every_storefront_change(
    session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    context, _, resources = await _seed_reference_matrix(session_factory)
    media = resources["media"]["ready"]

    def fail_audit(**_: object) -> None:
        raise RuntimeError("forced audit failure")

    initial = await _configuration_snapshot(session_factory, context.store_id)
    with pytest.raises(RuntimeError, match="forced audit failure"):
        async with session_factory.begin() as session:
            service = StorefrontConfigurationService(session)
            monkeypatch.setattr(service.audit, "record_store_event", fail_audit)
            await service.replace_section(
                context,
                expected_version=0,
                section="homepage",
                value=_homepage_for_reference("media", media.id),
            )
    assert await _configuration_snapshot(session_factory, context.store_id) == initial

    async with session_factory.begin() as session:
        await StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=0,
            section="homepage",
            value=_homepage_for_reference("media", media.id),
        )
    before_publish = await _configuration_snapshot(session_factory, context.store_id)
    with pytest.raises(RuntimeError, match="forced audit failure"):
        async with session_factory.begin() as session:
            service = StorefrontConfigurationService(session)
            monkeypatch.setattr(service.audit, "record_store_event", fail_audit)
            await service.publish(context, 1)
    assert await _configuration_snapshot(session_factory, context.store_id) == before_publish


async def test_concurrent_initial_writers_produce_one_revision_and_one_stale_conflict(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _, _, _ = await _seed(session_factory, f"phase4b-concurrent-{uuid4().hex}.example.com")

    async def write(display_name: str) -> object:
        try:
            async with session_factory.begin() as session:
                return await StorefrontConfigurationService(session).replace_section(
                    context,
                    expected_version=0,
                    section="branding",
                    value=BrandingConfiguration(display_name=display_name),
                )
        except StorefrontConfigurationConflictError as error:
            return error

    results = await asyncio.gather(write("First"), write("Second"))
    assert sum(isinstance(result, StorefrontConfigurationConflictError) for result in results) == 1
    snapshot = await _configuration_snapshot(session_factory, context.store_id)
    assert snapshot[0] == 1
    assert snapshot[1] == 0
    assert snapshot[2] == 1
    assert snapshot[5] == 1


async def test_role_contexts_enforce_read_manage_and_platform_store_selection(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    platform, foreign_platform, _, foreign_media = await _seed(
        session_factory, f"phase4b-roles-{uuid4().hex}.example.com"
    )

    def context(role: StoreRole) -> StoreAccessContext:
        return StoreAccessContext(
            platform.store_id,
            platform.principal_user_id,
            role,
            permissions_for_role(role),
            "store",
        )

    owner = context(StoreRole.STORE_OWNER)
    admin = context(StoreRole.STORE_ADMIN)
    product_manager = context(StoreRole.PRODUCT_MANAGER)
    viewer = context(StoreRole.VIEWER)
    async with session_factory.begin() as session:
        assert (await StorefrontConfigurationService(session).draft(product_manager)).version == 0
        assert (await StorefrontConfigurationService(session).draft(viewer)).version == 0
        owner_result = await StorefrontConfigurationService(session).replace_section(
            owner,
            expected_version=0,
            section="branding",
            value=BrandingConfiguration(display_name="Owner draft"),
        )
        assert owner_result.version == 1
    async with session_factory.begin() as session:
        admin_result = await StorefrontConfigurationService(session).replace_section(
            admin,
            expected_version=1,
            section="branding",
            value=BrandingConfiguration(display_name="Admin draft"),
        )
        assert admin_result.version == 2
    for denied in (product_manager, viewer):
        async with session_factory.begin() as session:
            with pytest.raises(PermissionError):
                await StorefrontConfigurationService(session).replace_section(
                    denied,
                    expected_version=2,
                    section="branding",
                    value=BrandingConfiguration(display_name="Denied"),
                )
            with pytest.raises(PermissionError):
                await StorefrontConfigurationService(session).publish(denied, 2)
    async with session_factory.begin() as session:
        assert (
            await StorefrontConfigurationService(session).replace_section(
                platform,
                expected_version=2,
                section="theme",
                value=_theme("beauty", "#1D4ED8"),
            )
        ).version == 3
        with pytest.raises(StorefrontConfigurationValidationError):
            await StorefrontConfigurationService(session).replace_section(
                platform,
                expected_version=3,
                section="branding",
                value=BrandingConfiguration(
                    display_name="Cross-store asset", logo_asset_id=foreign_media.id
                ),
            )
    async with session_factory.begin() as session:
        foreign = await StorefrontConfigurationService(session).replace_section(
            foreign_platform,
            expected_version=0,
            section="branding",
            value=BrandingConfiguration(display_name="Selected foreign store"),
        )
        assert foreign.version == 1


async def _scalar(url: str, statement: str, parameters: dict[str, object] | None = None):
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection, connection.begin():
            return await connection.scalar(sa.text(statement), parameters or {})
    finally:
        await engine.dispose()


async def test_exact_grants_ownership_and_storefront_draft_denial(
    migrated_database: None,
) -> None:
    assert await _scalar(
        MIGRATION_URL,
        "SELECT has_table_privilege('commerce_storefront', "
        "'storefront_published_configurations', 'SELECT')",
    )
    view_columns = await _scalar(
        MIGRATION_URL,
        "SELECT array_agg(column_name ORDER BY ordinal_position) "
        "FROM information_schema.columns WHERE table_schema='public' "
        "AND table_name='storefront_published_configurations'",
    )
    assert list(view_columns) == [
        "store_id",
        "published_at",
        "branding",
        "theme",
        "navigation",
        "homepage",
    ]
    storefront_configuration_objects = await _scalar(
        MIGRATION_URL,
        "SELECT array_agg(table_name ORDER BY table_name) "
        "FROM information_schema.role_table_grants "
        "WHERE grantee='commerce_storefront' AND table_schema='public' "
        "AND table_name LIKE 'storefront_%'",
    )
    assert list(storefront_configuration_objects) == ["storefront_published_configurations"]
    for role in ("commerce_storefront", "commerce_storefront_app", "commerce_auth"):
        for table in (
            "storefront_configurations",
            "storefront_configuration_revisions",
            "storefront_revision_references",
        ):
            assert not await _scalar(
                MIGRATION_URL,
                "SELECT has_table_privilege(:role, :table, 'SELECT')",
                {"role": role, "table": table},
            )
    for table in (
        "storefront_configurations",
        "storefront_configuration_revisions",
        "storefront_revision_references",
    ):
        assert await _scalar(
            MIGRATION_URL,
            "SELECT tableowner = 'commerce_migration' FROM pg_tables WHERE tablename=:table",
            {"table": table},
        )
        for role in ("commerce_auth", "commerce_storefront", "commerce_storefront_app"):
            assert not await _scalar(
                MIGRATION_URL,
                "SELECT has_any_column_privilege(:role, :table, 'SELECT, INSERT, UPDATE') "
                "OR has_table_privilege(:role, :table, "
                "'DELETE, TRUNCATE, REFERENCES, TRIGGER')",
                {"role": role, "table": table},
            )
        assert not await _scalar(
            MIGRATION_URL,
            "SELECT EXISTS (SELECT 1 FROM information_schema.table_privileges "
            "WHERE table_schema='public' AND table_name=:table AND grantee='PUBLIC') "
            "OR EXISTS (SELECT 1 FROM information_schema.column_privileges "
            "WHERE table_schema='public' AND table_name=:table AND grantee='PUBLIC')",
            {"table": table},
        )
        assert not await _scalar(
            MIGRATION_URL,
            "SELECT has_table_privilege('commerce_runtime', :table, 'DELETE') "
            "OR has_table_privilege('commerce_runtime', :table, 'TRUNCATE')",
            {"table": table},
        )
    assert await _scalar(
        MIGRATION_URL,
        "SELECT viewowner = 'commerce_migration' FROM pg_views "
        "WHERE viewname='storefront_published_configurations'",
    )
    assert not await _scalar(
        MIGRATION_URL,
        "SELECT has_function_privilege('commerce_runtime', "
        "'guard_storefront_revision_history()', 'EXECUTE')",
    )
    for table, privilege, expected in (
        (
            "storefront_configuration_revisions",
            "INSERT",
            {
                "store_id",
                "revision_number",
                "branding",
                "theme",
                "navigation",
                "homepage",
                "created_by_user_id",
            },
        ),
        (
            "storefront_configurations",
            "INSERT",
            {
                "store_id",
                "draft_revision_id",
                "published_revision_id",
                "published_at",
                "published_by_user_id",
            },
        ),
        (
            "storefront_configurations",
            "UPDATE",
            {
                "draft_revision_id",
                "published_revision_id",
                "version",
                "updated_at",
                "published_at",
                "published_by_user_id",
            },
        ),
        (
            "storefront_revision_references",
            "INSERT",
            {
                "store_id",
                "revision_id",
                "reference_path",
                "target_type",
                "media_asset_id",
                "product_id",
                "category_id",
                "collection_id",
            },
        ),
    ):
        actual = await _scalar(
            MIGRATION_URL,
            "SELECT array_agg(column_name ORDER BY column_name) "
            "FROM information_schema.column_privileges "
            "WHERE grantee='commerce_runtime' AND table_schema='public' "
            "AND table_name=:table AND privilege_type=:privilege",
            {"table": table, "privilege": privilege},
        )
        assert set(actual or []) == expected
    engine = create_async_engine(STOREFRONT_URL)
    try:
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError):
                await connection.execute(sa.text("SELECT * FROM storefront_configurations"))
        for statement in (
            "INSERT INTO storefront_configurations DEFAULT VALUES",
            "UPDATE storefront_published_configurations SET published_at = published_at",
            "DELETE FROM storefront_published_configurations",
            "TRUNCATE TABLE storefront_configuration_revisions",
        ):
            with pytest.raises(DBAPIError):
                async with engine.begin() as connection:
                    await connection.execute(sa.text(statement))
    finally:
        await engine.dispose()


def test_migration_0017_round_trip(migrated_database: None) -> None:
    command.downgrade(_config(), "0016")
    try:
        assert not asyncio.run(
            _scalar(
                MIGRATION_URL,
                "SELECT to_regclass('public.storefront_configurations') IS NOT NULL",
            )
        )
        assert asyncio.run(
            _scalar(
                MIGRATION_URL,
                "SELECT has_table_privilege('commerce_storefront', 'products', 'SELECT')",
            )
        )
    finally:
        command.upgrade(_config(), "head")
    assert asyncio.run(
        _scalar(
            MIGRATION_URL,
            "SELECT to_regclass('public.storefront_published_configurations') IS NOT NULL",
        )
    )
