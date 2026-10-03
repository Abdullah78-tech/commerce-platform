"""Phase 3F checks on a newly named disposable PostgreSQL 18 database."""

import asyncio
import io
import os
import random
import threading
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from PIL import Image
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import models  # noqa: F401 -- register ORM metadata
from app.core.config import get_settings, validate_database_url
from app.database.base import Base
from app.models.audit_log import AuditLog
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.store import Store
from app.models.user import User
from app.schemas.catalog import ProductCreateRequest
from app.schemas.media import (
    GalleryItemInput,
    MediaAssetResponse,
    ReplaceProductGalleryRequest,
    ReplaceVariantGalleryRequest,
)
from app.schemas.pricing import ReadinessBlockerCode, VariantPriceCreateRequest
from app.schemas.variants import VariantCreateRequest
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, StoreRole
from app.services import media as media_module
from app.services import readiness as readiness_module
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.currency_settings import CurrencySettingsService
from app.services.media import MediaService
from app.services.media_image import MediaValidationError
from app.services.media_storage import LocalMediaStorage, MediaStorageError
from app.services.pricing import PricingService
from app.services.readiness import ReadinessBlockedError, ReadinessService
from app.services.variants import VariantService

MIGRATION_URL = os.getenv("PHASE3F_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3F_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3F_AUTH_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3F_EXPECTED_DATABASE", "")
MEDIA_ROOT = os.getenv("PHASE3F_MEDIA_ROOT", "")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL, MEDIA_ROOT)),
    reason="requires a new disposable Phase 3F PostgreSQL 18 database and media root",
)


async def _preflight() -> None:
    if os.getenv("PHASE3F_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3F disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3f_test_"):
        raise RuntimeError("Use a newly named phase3f_test_ database")
    identities = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
    ):
        validate_database_url("Phase 3F test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3F database")
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                identity = (
                    await connection.execute(
                        sa.text(
                            "SELECT current_database(), current_schema(), "
                            "(SELECT oid FROM pg_database WHERE datname = current_database()), "
                            "current_setting('server_version_num')::integer"
                        )
                    )
                ).one()
                occupied = await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (SELECT 1 FROM pg_class c
                    JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S'))
                """)
                )
                if identity[0] != EXPECTED_DATABASE or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing an existing or unexpected database")
                if identity[3] < 180000:
                    raise RuntimeError("PostgreSQL 18 is required")
                identities.append(tuple(identity))
        finally:
            await engine.dispose()
    if len(set(identities)) != 1:
        raise RuntimeError("Database identities differ")


async def _legacy_state() -> list[tuple[str, str, str | None]]:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                sa.text("""
                SELECT c.relname, c.relowner::regrole::text,
                       (
                           SELECT string_agg(privilege::text, ',' ORDER BY privilege::text)
                           FROM unnest(c.relacl) privilege
                           WHERE privilege::text NOT LIKE 'commerce_storefront=%'
                       ) AS legacy_acl
                FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relkind IN ('r','p','S')
                  AND c.relname NOT IN (
                      'media_assets', 'product_media_assignments', 'variant_media_assignments',
                      'promotions', 'promotion_scope_assignments',
                      'storefront_configuration_revisions',
                      'storefront_configurations',
                      'storefront_revision_references',
                      'carts', 'cart_items', 'cart_events',
                      'cart_idempotency_records')
                  AND c.relname NOT LIKE 'inventory_%'
                ORDER BY c.relname
            """)
            )
            return [tuple(row) for row in rows]
    finally:
        await engine.dispose()


async def _media_tables_absent() -> bool:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            return not bool(
                await connection.scalar(
                    sa.text("""
                SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname='public'
                  AND tablename IN (
                    'media_assets','product_media_assignments','variant_media_assignments'))
            """)
                )
            )
    finally:
        await engine.dispose()


async def _remove_marker() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.begin() as connection:
            if await connection.scalar(sa.text("SELECT version_num FROM alembic_version")):
                raise RuntimeError("Downgrade did not reach base")
            await connection.execute(sa.text("DROP TABLE alembic_version"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def migrated_database() -> Iterator[None]:
    if Path(MEDIA_ROOT).exists() and any(Path(MEDIA_ROOT).iterdir()):
        raise RuntimeError("Use a new empty Phase 3F media root")
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("COMMERCE_MEDIA_LOCAL_ROOT", MEDIA_ROOT)
        get_settings.cache_clear()
        config = Config(str(BACKEND / "alembic.ini"))
        command.upgrade(config, "head")
        legacy = asyncio.run(_legacy_state())
        command.downgrade(config, "0011")
        assert asyncio.run(_media_tables_absent())
        assert asyncio.run(_legacy_state()) == legacy
        command.upgrade(config, "head")
        assert asyncio.run(_legacy_state()) == legacy
        try:
            yield
        finally:
            command.downgrade(config, "base")
            asyncio.run(_remove_marker())
            get_settings.cache_clear()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as database_session:
        yield database_session
    await engine.dispose()


def _context(store: Store, user: User) -> StoreAccessContext:
    return StoreAccessContext(
        store_id=store.id,
        principal_user_id=user.id,
        role=StoreRole.STORE_OWNER,
        permissions=frozenset(ROLE_PERMISSIONS[StoreRole.STORE_OWNER]),
        authorization_scope="store",
    )


def _png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (5, 4), "teal").save(output, format="PNG")
    return output.getvalue()


def _compressed_webp() -> bytes:
    image = Image.new("RGB", (48, 48))
    generator = random.Random(3)
    image.putdata(
        [
            (generator.randrange(256), generator.randrange(256), generator.randrange(256))
            for _ in range(48 * 48)
        ]
    )
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=1, method=6)
    return output.getvalue()


async def _store_actor(session: AsyncSession) -> tuple[Store, User, StoreAccessContext]:
    suffix = uuid4().hex[:12]
    store = Store(name="Media Store", slug=f"media-{suffix}")
    actor = User(email=f"media-{suffix}@example.com")
    session.add_all([store, actor])
    await session.flush()
    return store, actor, _context(store, actor)


async def _asset(session: AsyncSession, context: StoreAccessContext) -> MediaAsset:
    return await MediaService(session).upload(
        context, filename="image.png", content_type="image/png", content=_png()
    )


class PausedAvailabilityStorage(LocalMediaStorage):
    def __init__(self) -> None:
        super().__init__(get_settings())
        self.entered = threading.Event()
        self.release = threading.Event()

    def available(self, key: str, expected_size: int, expected_checksum: str) -> bool:
        self.entered.set()
        if not self.release.wait(timeout=1):
            return False
        return super().available(key, expected_size, expected_checksum)


async def _release_from_heartbeat(storage: PausedAvailabilityStorage) -> bool:
    if not await asyncio.to_thread(storage.entered.wait, 10):
        return False
    storage.release.set()
    return True


async def test_schema_grants_ownership_and_metadata() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:

            def compare(sync_connection: sa.Connection) -> list:
                context = MigrationContext.configure(
                    sync_connection,
                    opts={
                        "compare_type": True,
                        "compare_server_default": True,
                    },
                )
                return compare_metadata(context, Base.metadata)

            assert await connection.run_sync(compare) == []
            expected_updates = {
                "media_assets": {
                    "status",
                    "version",
                    "checksum_sha256",
                    "mime_type",
                    "byte_size",
                    "width",
                    "height",
                    "failure_code",
                    "ready_at",
                    "failed_at",
                    "archived_at",
                    "updated_at",
                },
                "product_media_assignments": {"removed_at"},
                "variant_media_assignments": {"removed_at"},
            }
            for table, columns in expected_updates.items():
                actual = (
                    (
                        await connection.execute(
                            sa.text("""
                    SELECT column_name FROM information_schema.column_privileges
                    WHERE grantee='commerce_runtime' AND table_schema='public'
                      AND table_name=:table AND privilege_type='UPDATE'
                """),
                            {"table": table},
                        )
                    )
                    .scalars()
                    .all()
                )
                assert set(actual) == columns
                assert await connection.scalar(
                    sa.text("""
                    SELECT has_table_privilege('commerce_runtime', :table, 'SELECT')
                       AND has_table_privilege('commerce_runtime', :table, 'INSERT')
                       AND NOT has_table_privilege('commerce_runtime', :table, 'DELETE')
                       AND NOT has_table_privilege('commerce_runtime', :table, 'TRUNCATE')
                       AND NOT has_table_privilege('commerce_auth', :table, 'SELECT')
                       AND NOT has_table_privilege('commerce_auth', :table, 'INSERT')
                       AND NOT has_table_privilege('commerce_auth', :table, 'UPDATE')
                       AND NOT has_table_privilege('commerce_auth', :table, 'DELETE')
                       AND NOT has_table_privilege('commerce_auth', :table, 'TRUNCATE')
                """),
                    {"table": table},
                )
                assert await connection.scalar(
                    sa.text(
                        "SELECT relowner='commerce_migration'::regrole FROM pg_class "
                        "WHERE oid=to_regclass(:table)"
                    ),
                    {"table": table},
                )
                assert not await connection.scalar(
                    sa.text("""
                    SELECT EXISTS (SELECT 1 FROM information_schema.role_table_grants
                    WHERE table_name=:table AND grantee IN ('commerce_auth','PUBLIC'))
                """),
                    {"table": table},
                )
            assert not await connection.scalar(
                sa.text("SELECT has_schema_privilege('commerce_runtime','public','CREATE')")
            )
            assert not await connection.scalar(
                sa.text(
                    "SELECT EXISTS (SELECT 1 FROM pg_class WHERE relkind='S' "
                    "AND relnamespace='public'::regnamespace)"
                )
            )
            for model in (MediaAsset, ProductMediaAssignment, VariantMediaAssignment):
                table = model.__table__
                assert isinstance(table, sa.Table)
                names = (
                    (
                        await connection.execute(
                            sa.text("""
                    SELECT conname FROM pg_constraint
                    WHERE conrelid=to_regclass(:table) AND contype <> 'n'
                """),
                            {"table": table.name},
                        )
                    )
                    .scalars()
                    .all()
                )
                assert set(names) == {constraint.name for constraint in table.constraints}
    finally:
        await engine.dispose()


async def test_upload_gallery_noop_order_variant_and_store_scope(session: AsyncSession) -> None:
    store, actor, context = await _store_actor(session)
    foreign = Store(name="Foreign Media Store", slug=f"foreign-media-{uuid4().hex[:12]}")
    session.add(foreign)
    await session.flush()
    foreign_context = _context(foreign, actor)
    product = Product(store_id=store.id, name="Media Product", slug="media-product")
    session.add(product)
    await session.flush()
    variant = ProductVariant(
        store_id=store.id, product_id=product.id, combination_key="", sku="MEDIA-ONE"
    )
    session.add(variant)
    await session.flush()
    service = MediaService(session)
    first = await _asset(session, context)
    second = await _asset(session, context)
    assert first.status == second.status == "ready"
    assert first.id.version == second.id.version == 7
    assert first.checksum_sha256 and len(first.checksum_sha256) == 64
    assert first.byte_size and first.width == 5 and first.height == 4
    assert "storage_key" not in MediaAssetResponse.model_validate(first).model_dump()
    content, mime_type = await service.content(context, first.id)
    assert mime_type == "image/png" and content.startswith(b"\x89PNG")
    assert {
        row.id for row in await service.list_assets(context, cursor=None, limit=10, status="ready")
    } >= {first.id, second.id}
    with pytest.raises(CatalogNotFoundError):
        await service.asset(foreign_context, first.id)
    with pytest.raises(CatalogNotFoundError):
        await service.product_gallery(foreign_context, product.id)
    with pytest.raises(CatalogNotFoundError):
        await service.content(foreign_context, first.id)

    replacement = ReplaceProductGalleryRequest(
        expected_version=product.version,
        primary_asset_id=first.id,
        items=[
            GalleryItemInput(asset_id=first.id, alt_text="Front view"),
            GalleryItemInput(asset_id=second.id, alt_text="Side view"),
        ],
    )
    gallery = await service.replace_product_gallery(context, product.id, replacement)
    assert [item.asset_id for item in gallery.items] == [first.id, second.id]
    assert [item.sort_position for item in gallery.items] == [0, 1]
    assert [item.is_primary for item in gallery.items] == [True, False]
    version = product.version
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    same = await service.replace_product_gallery(
        context, product.id, replacement.model_copy(update={"expected_version": version})
    )
    assert same.product_version == version
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    with pytest.raises(CatalogConflictError):
        await service.replace_product_gallery(context, product.id, replacement)

    gallery = await service.set_primary(context, product.id, product.version, second.id)
    assert [item.is_primary for item in gallery.items] == [False, True]
    gallery = await service.reorder(context, product.id, product.version, [second.id, first.id])
    assert [item.asset_id for item in gallery.items] == [second.id, first.id]
    gallery = await service.update_alt_text(
        context, product.id, gallery.items[0].assignment_id, product.version, "  New side view "
    )
    assert gallery.items[0].alt_text == "New side view"
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(ProductMediaAssignment)
            .where(ProductMediaAssignment.removed_at.is_not(None))
        )
        or 0
    ) >= 4
    with pytest.raises(CatalogValidationError, match="new primary"):
        await service.remove_assignment(
            context, product.id, gallery.items[0].assignment_id, product.version
        )
    gallery = await service.remove_assignment(
        context, product.id, gallery.items[1].assignment_id, product.version
    )
    assert len(gallery.items) == 1 and gallery.items[0].asset_id == second.id

    variant_gallery = await service.replace_variant_gallery(
        context,
        product.id,
        variant.id,
        ReplaceVariantGalleryRequest(
            expected_product_version=product.version,
            expected_variant_version=variant.version,
            items=[GalleryItemInput(asset_id=first.id, alt_text="Blue finish")],
        ),
    )
    assert variant_gallery.items[0].asset_id == first.id
    assert variant_gallery.variant_version == variant.version
    version, variant_version = product.version, variant.version
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    same_variant = await service.replace_variant_gallery(
        context,
        product.id,
        variant.id,
        ReplaceVariantGalleryRequest(
            expected_product_version=version,
            expected_variant_version=variant_version,
            items=[GalleryItemInput(asset_id=first.id, alt_text="Blue finish")],
        ),
    )
    assert same_variant.product_version == version
    assert same_variant.variant_version == variant_version
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    with pytest.raises(CatalogNotFoundError):
        await service.replace_variant_gallery(
            foreign_context,
            product.id,
            variant.id,
            ReplaceVariantGalleryRequest(
                expected_product_version=version,
                expected_variant_version=variant_version,
                items=[GalleryItemInput(asset_id=first.id, alt_text="Blue finish")],
            ),
        )
    foreign_asset = await _asset(session, foreign_context)
    with pytest.raises(CatalogValidationError, match="ready store media"):
        await service.replace_product_gallery(
            context,
            product.id,
            ReplaceProductGalleryRequest(
                expected_version=product.version,
                primary_asset_id=foreign_asset.id,
                items=[GalleryItemInput(asset_id=foreign_asset.id, alt_text="Foreign")],
            ),
        )


@pytest.mark.parametrize("gallery_kind", ["product", "variant"])
async def test_gallery_availability_does_not_block_event_loop(
    session: AsyncSession, gallery_kind: str
) -> None:
    store, _actor, context = await _store_actor(session)
    product = Product(store_id=store.id, name="Threaded Gallery", slug="threaded-gallery")
    session.add(product)
    await session.flush()
    variant = ProductVariant(
        store_id=store.id, product_id=product.id, combination_key="", sku="THREADED-MEDIA"
    )
    session.add(variant)
    await session.flush()
    asset = await _asset(session, context)
    storage = PausedAvailabilityStorage()
    service = MediaService(session, storage=storage)
    item = GalleryItemInput(asset_id=asset.id, alt_text="Threaded check")
    product_payload = ReplaceProductGalleryRequest(
        expected_version=product.version, primary_asset_id=asset.id, items=[item]
    )
    variant_payload = ReplaceVariantGalleryRequest(
        expected_product_version=product.version,
        expected_variant_version=variant.version,
        items=[item],
    )
    heartbeat = asyncio.create_task(_release_from_heartbeat(storage))
    try:
        if gallery_kind == "product":
            await asyncio.wait_for(
                service.replace_product_gallery(context, product.id, product_payload), timeout=12
            )
        else:
            await asyncio.wait_for(
                service.replace_variant_gallery(context, product.id, variant.id, variant_payload),
                timeout=12,
            )
    finally:
        storage.release.set()
    assert await heartbeat
    product_version, variant_version = product.version, variant.version
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    if gallery_kind == "product":
        await service.replace_product_gallery(
            context,
            product.id,
            product_payload.model_copy(update={"expected_version": product_version}),
        )
    else:
        await service.replace_variant_gallery(
            context,
            product.id,
            variant.id,
            variant_payload.model_copy(
                update={
                    "expected_product_version": product_version,
                    "expected_variant_version": variant_version,
                }
            ),
        )
    await session.flush()
    assert (product.version, variant.version) == (product_version, variant_version)
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count


async def test_product_readiness_availability_does_not_block_event_loop(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _actor, context = await _store_actor(session)
    product = Product(store_id=store.id, name="Threaded Readiness", slug="threaded-readiness")
    session.add(product)
    await session.flush()
    asset = await _asset(session, context)
    await MediaService(session).replace_product_gallery(
        context,
        product.id,
        ReplaceProductGalleryRequest(
            expected_version=product.version,
            primary_asset_id=asset.id,
            items=[GalleryItemInput(asset_id=asset.id, alt_text="Ready image")],
        ),
    )
    storage = PausedAvailabilityStorage()
    monkeypatch.setattr(readiness_module, "LocalMediaStorage", lambda _settings: storage)
    heartbeat = asyncio.create_task(_release_from_heartbeat(storage))
    try:
        result = await asyncio.wait_for(
            ReadinessService(session).product_readiness(context=context, product_id=product.id),
            timeout=12,
        )
    finally:
        storage.release.set()
    assert await heartbeat
    assert ReadinessBlockerCode.PRODUCT_MEDIA_UNAVAILABLE not in {
        blocker.code for blocker in result.blockers
    }


async def test_direct_service_upload_limit_rejects_without_mutation(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store, _actor, context = await _store_actor(session)
    service = MediaService(
        session, settings=get_settings().model_copy(update={"media_upload_max_bytes": 1024})
    )

    async def counts() -> tuple[int | None, int | None, int | None, int | None]:
        return (
            await session.scalar(sa.select(sa.func.count()).select_from(MediaAsset)),
            await session.scalar(sa.select(sa.func.count()).select_from(ProductMediaAssignment)),
            await session.scalar(sa.select(sa.func.count()).select_from(VariantMediaAssignment)),
            await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)),
        )

    before = await counts()
    with monkeypatch.context() as patch:

        def unexpected_processing(*_args: object) -> None:
            raise AssertionError("oversized input reached image processing")

        patch.setattr(media_module, "sanitize_with_timeout", unexpected_processing)
        with pytest.raises(MediaValidationError) as raw_error:
            await service.upload(
                context,
                filename="oversized.png",
                content_type="image/png",
                content=b"x" * 1025,
            )
    assert raw_error.value.code == "too_large"
    assert await counts() == before

    compressed = _compressed_webp()
    assert len(compressed) < 1024
    with pytest.raises(MediaValidationError) as output_error:
        await service.upload(
            context,
            filename="small.webp",
            content_type="image/webp",
            content=compressed,
        )
    assert output_error.value.code == "too_large"
    assert await counts() == before


async def test_processing_failed_archived_and_missing_media_block_readiness(
    session: AsyncSession,
) -> None:
    store, actor, context = await _store_actor(session)
    product = Product(store_id=store.id, name="Blocked Product", slug="blocked-product")
    session.add(product)
    await session.flush()
    readiness_service = ReadinessService(session)
    initial = await readiness_service.product_readiness(context=context, product_id=product.id)
    assert ReadinessBlockerCode.PRODUCT_MEDIA_MISSING in {item.code for item in initial.blockers}
    asset = MediaAsset(
        store_id=store.id,
        created_by_user_id=actor.id,
        storage_provider="local",
        storage_key=LocalMediaStorage(get_settings()).generate_key("png"),
        status="processing",
    )
    session.add(asset)
    await session.flush()
    session.add(
        ProductMediaAssignment(
            store_id=store.id,
            product_id=product.id,
            asset_id=asset.id,
            sort_position=0,
            is_primary=True,
            alt_text="Pending image",
        )
    )
    await session.flush()
    for state in ("processing", "failed", "archived", "ready"):
        now = datetime.now(UTC)
        asset.status = state
        if state == "failed":
            asset.failed_at = now
            asset.failure_code = "invalid_image"
        elif state == "archived":
            asset.archived_at = now
        elif state == "ready":
            asset.failed_at = None
            asset.failure_code = None
            asset.archived_at = None
            asset.ready_at = now
            asset.mime_type = "image/png"
            asset.checksum_sha256 = "a" * 64
            asset.byte_size = 10
            asset.width = 5
            asset.height = 4
        asset.updated_at = now
        await session.flush()
        readiness = await readiness_service.product_readiness(
            context=context, product_id=product.id
        )
        assert ReadinessBlockerCode.PRODUCT_MEDIA_UNAVAILABLE in {
            item.code for item in readiness.blockers
        }
    before = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) or 0
    with pytest.raises(ReadinessBlockedError):
        await readiness_service.activate_product(
            context=context, product_id=product.id, expected_version=product.version
        )
    assert product.status == "draft" and product.version == 1
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == before


async def test_active_product_media_invariant_and_activation(session: AsyncSession) -> None:
    store, _actor, context = await _store_actor(session)
    catalog = CatalogService(session)
    media = MediaService(session)
    readiness = ReadinessService(session)
    product = await catalog.create_product(
        context=context, payload=ProductCreateRequest(name="Active Media", slug="active-media")
    )
    variant = await VariantService(session).create_variant(
        context=context,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            sku=f"MEDIA-{uuid4().hex[:10]}",
            selections=[],
        ),
    )
    configuration = await CurrencySettingsService(session).initialize(
        context=context, currency_code="USD"
    )
    await PricingService(session).create_price(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantPriceCreateRequest(
            price_list_id=configuration.default_price_list.id, amount_minor=1000
        ),
    )
    await readiness.activate_variant(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        expected_product_version=product.version,
        expected_variant_version=variant.version,
    )
    before_media = await readiness.product_readiness(context=context, product_id=product.id)
    assert ReadinessBlockerCode.PRODUCT_MEDIA_MISSING in {
        item.code for item in before_media.blockers
    }
    first = await _asset(session, context)
    second = await _asset(session, context)
    await media.replace_product_gallery(
        context,
        product.id,
        ReplaceProductGalleryRequest(
            expected_version=product.version,
            primary_asset_id=first.id,
            items=[GalleryItemInput(asset_id=first.id, alt_text="Main view")],
        ),
    )
    stored_path = Path(MEDIA_ROOT) / first.storage_key
    original_bytes = await asyncio.to_thread(stored_path.read_bytes)
    await asyncio.to_thread(stored_path.write_bytes, b"x" * len(original_bytes))
    corrupted = await readiness.product_readiness(context=context, product_id=product.id)
    assert ReadinessBlockerCode.PRODUCT_MEDIA_UNAVAILABLE in {
        item.code for item in corrupted.blockers
    }
    with pytest.raises(CatalogValidationError, match="ready store media"):
        await media.replace_product_gallery(
            context,
            product.id,
            ReplaceProductGalleryRequest(
                expected_version=product.version,
                primary_asset_id=first.id,
                items=[GalleryItemInput(asset_id=first.id, alt_text="Main view")],
            ),
        )
    await asyncio.to_thread(stored_path.write_bytes, original_bytes)
    assert (await readiness.product_readiness(context=context, product_id=product.id)).ready
    await readiness.activate_product(
        context=context, product_id=product.id, expected_version=product.version
    )
    assert product.status == "active"
    version = product.version
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    current = await media.product_gallery(context, product.id)
    with pytest.raises(CatalogValidationError, match="primary"):
        await media.replace_product_gallery(
            context,
            product.id,
            ReplaceProductGalleryRequest(expected_version=version, primary_asset_id=None, items=[]),
        )
    with pytest.raises(CatalogValidationError, match="active product"):
        await media.archive(context, first.id, first.version)
    assert product.status == "active" and product.version == version
    assert first.status == "ready"
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    assert (await media.product_gallery(context, product.id)).items == current.items
    await media.replace_product_gallery(
        context,
        product.id,
        ReplaceProductGalleryRequest(
            expected_version=version,
            primary_asset_id=second.id,
            items=[GalleryItemInput(asset_id=second.id, alt_text="Replacement")],
        ),
    )
    assert product.status == "active"
    assert (await readiness.product_readiness(context=context, product_id=product.id)).ready
    await media.archive(context, first.id, first.version)
    assert first.status == "archived"
    with pytest.raises(CatalogValidationError, match="ready store media"):
        await media.replace_product_gallery(
            context,
            product.id,
            ReplaceProductGalleryRequest(
                expected_version=product.version,
                primary_asset_id=first.id,
                items=[GalleryItemInput(asset_id=first.id, alt_text="Archived")],
            ),
        )


async def test_invalid_upload_and_transaction_rollback(session: AsyncSession) -> None:
    store, _actor, context = await _store_actor(session)
    service = MediaService(session)
    audit_before = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    with pytest.raises(MediaValidationError):
        await service.upload(
            context, filename="file.jpg", content_type="image/jpeg", content=_png()
        )
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_before
    product = Product(store_id=store.id, name="Rollback Product", slug="rollback-product")
    session.add(product)
    await session.flush()
    asset = await _asset(session, context)
    audit_before = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    version = product.version
    with pytest.raises(RuntimeError, match="abort after flush"):
        async with session.begin_nested():
            await service.replace_product_gallery(
                context,
                product.id,
                ReplaceProductGalleryRequest(
                    expected_version=version,
                    primary_asset_id=asset.id,
                    items=[GalleryItemInput(asset_id=asset.id, alt_text="Rollback image")],
                ),
            )
            await session.flush()
            raise RuntimeError("abort after flush")
    await session.refresh(product)
    assert product.version == version
    assert not (await media_rows(session, store.id, product.id))
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_before


async def media_rows(
    session: AsyncSession, store_id: UUID, product_id: UUID
) -> list[ProductMediaAssignment]:
    return list(
        await session.scalars(
            sa.select(ProductMediaAssignment).where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.product_id == product_id,
                ProductMediaAssignment.removed_at.is_(None),
            )
        )
    )


async def test_direct_sql_store_constraints_primary_uniqueness_and_history(
    session: AsyncSession,
) -> None:
    store, actor, _context_value = await _store_actor(session)
    foreign = Store(name="Foreign FK", slug=f"foreign-fk-{uuid4().hex[:12]}")
    session.add(foreign)
    await session.flush()
    product = Product(store_id=store.id, name="FK Product", slug="fk-product")
    session.add(product)
    await session.flush()
    first = MediaAsset(
        store_id=store.id,
        created_by_user_id=actor.id,
        status="processing",
        storage_provider="local",
        storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
    )
    second = MediaAsset(
        store_id=store.id,
        created_by_user_id=actor.id,
        status="processing",
        storage_provider="local",
        storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
    )
    outsider = MediaAsset(
        store_id=foreign.id,
        created_by_user_id=actor.id,
        status="processing",
        storage_provider="local",
        storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
    )
    session.add_all([first, second, outsider])
    await session.flush()
    assert first.id.version == 7

    async def rejects(statement: str, params: dict, name: str) -> None:
        with pytest.raises(IntegrityError) as error:
            async with session.begin_nested():
                await session.execute(sa.text(statement), params)
                await session.flush()
        assert name in str(error.value)

    await rejects(
        """INSERT INTO product_media_assignments
           (store_id, product_id, asset_id, sort_position, is_primary, alt_text)
           VALUES (:store, :product, :asset, 0, true, 'Other store')""",
        {"store": store.id, "product": product.id, "asset": outsider.id},
        "fk_product_media_store_asset",
    )
    await rejects(
        """INSERT INTO media_assets
           (store_id, created_by_user_id, storage_provider, storage_key)
           VALUES (:store, :actor, 'local', '../private.png')""",
        {"store": store.id, "actor": actor.id},
        "ck_media_assets_storage_key_opaque",
    )
    await rejects(
        """UPDATE media_assets SET status='ready' WHERE id=:asset""",
        {"asset": first.id},
        "ck_media_assets_lifecycle_valid",
    )
    session.add(
        ProductMediaAssignment(
            store_id=store.id,
            product_id=product.id,
            asset_id=first.id,
            sort_position=0,
            is_primary=True,
            alt_text="First",
        )
    )
    await session.flush()
    await rejects(
        """INSERT INTO product_media_assignments
           (store_id, product_id, asset_id, sort_position, is_primary, alt_text)
           VALUES (:store, :product, :asset, 1, true, 'Second')""",
        {"store": store.id, "product": product.id, "asset": second.id},
        "uq_product_media_current_primary",
    )
    await rejects(
        """INSERT INTO product_media_assignments
           (store_id, product_id, asset_id, sort_position, is_primary, alt_text)
           VALUES (:store, :product, :asset, 0, false, 'Second')""",
        {"store": store.id, "product": product.id, "asset": second.id},
        "uq_product_media_current_position",
    )
    await rejects(
        """INSERT INTO product_media_assignments
           (store_id, product_id, asset_id, sort_position, is_primary, alt_text)
           VALUES (:store, :product, :asset, 1, false, '')""",
        {"store": store.id, "product": product.id, "asset": second.id},
        "ck_product_media_assignments_alt_text_valid",
    )
    await rejects(
        """INSERT INTO product_media_assignments
           (store_id, product_id, asset_id, sort_position, is_primary, alt_text,
            assigned_at, removed_at)
           VALUES (:store, :product, :asset, 1, false, 'Second',
                   '2026-01-02T00:00:00Z'::timestamptz,
                   '2026-01-01T00:00:00Z'::timestamptz)""",
        {"store": store.id, "product": product.id, "asset": second.id},
        "ck_product_media_assignments_removal_after_assignment",
    )
    variant = ProductVariant(
        store_id=store.id, product_id=product.id, combination_key="", sku="FK-MEDIA"
    )
    session.add(variant)
    await session.flush()
    await rejects(
        """INSERT INTO variant_media_assignments
           (store_id, product_id, variant_id, asset_id, sort_position, alt_text)
           VALUES (:store, :product, :variant, :asset, 0, 'Foreign')""",
        {"store": store.id, "product": product.id, "variant": variant.id, "asset": outsider.id},
        "fk_variant_media_store_asset",
    )


async def test_failed_storage_is_classified_and_archival_is_irreversible(
    session: AsyncSession,
) -> None:
    _store, _actor, context = await _store_actor(session)

    class BrokenStorage(LocalMediaStorage):
        def write(self, key: str, content: bytes) -> None:
            raise MediaStorageError("E:\\private\\secret.jpg")

    service = MediaService(session, storage=BrokenStorage(get_settings()))
    failed = await service.upload(
        context, filename="image.png", content_type="image/png", content=_png()
    )
    assert failed.status == "failed" and failed.failure_code == "storage_failure"
    assert failed.failed_at is not None and failed.ready_at is None
    assert "private" not in str(MediaAssetResponse.model_validate(failed).model_dump())
    before = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) or 0
    archived = await service.archive(context, failed.id, failed.version)
    assert archived.status == "archived" and archived.archived_at is not None
    archive_version = archived.version
    repeated = await service.archive(context, failed.id, archive_version)
    assert repeated.version == archive_version
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == before + 1
