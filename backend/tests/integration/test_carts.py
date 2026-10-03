"""Phase 4D-A persistent-cart and reservation checks on disposable PostgreSQL 18."""

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app import models  # noqa: F401 -- register complete ORM metadata
from app.core.config import Settings, get_settings, validate_database_url
from app.database.base import Base
from app.database.session import dispose_session_factories
from app.main import create_application
from app.models.cart import (
    Cart,
    CartItem,
    InventoryReservation,
)
from app.models.inventory import InventoryLevel, InventoryLocation, InventoryMovement
from app.models.media import MediaAsset, ProductMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.promotion import Promotion
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_domain import StoreDomain
from app.models.user import User
from app.security.cart import cart_secret_digest
from app.services.cart import (
    CartConflictError,
    CartIdempotencyConflictError,
    CartInventoryUnavailableError,
    CartNotFoundError,
    CartService,
    CartValidationError,
)
from app.services.media_storage import MediaStorage

MIGRATION_URL = os.getenv("PHASE4DA_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE4DA_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE4DA_AUTH_DATABASE_URL", "")
STOREFRONT_URL = os.getenv("PHASE4DA_STOREFRONT_DATABASE_URL", "")
CART_URL = os.getenv("PHASE4DA_CART_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE4DA_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL, STOREFRONT_URL, CART_URL)),
    reason="requires a newly named disposable Phase 4D-A PostgreSQL 18 database",
)

_UNIT = 1_000_000


class AvailableStorage(MediaStorage):
    provider_name = "test"

    def generate_key(self, extension: str) -> str:
        raise AssertionError("Cart reads must not generate media keys")

    def available(self, key: str, expected_size: int, expected_checksum: str) -> bool:
        return bool(key and expected_size > 0 and expected_checksum)

    def write(self, key: str, content: bytes) -> None:
        raise AssertionError("Cart reads must not write media")

    def delete(self, key: str) -> None:
        raise AssertionError("Cart reads must not delete media")

    def read(self, key: str) -> bytes:
        raise AssertionError("Cart reads must not load media bodies")


@dataclass(frozen=True, slots=True)
class Seed:
    store_id: UUID
    foreign_store_id: UUID
    actor_id: UUID
    variant_id: UUID
    product_id: UUID
    first_level_id: UUID
    second_level_id: UUID
    last_unit_variant_id: UUID
    last_unit_level_id: UUID
    rollback_variant_id: UUID
    rollback_level_id: UUID
    backorder_variant_id: UUID
    backorder_level_id: UUID
    scaled_variant_id: UUID
    foreign_variant_id: UUID
    unavailable_variant_ids: tuple[UUID, ...]


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


def _settings() -> Settings:
    return Settings(environment="test", cart_database_url=CART_URL)


async def _preflight() -> None:
    if os.getenv("PHASE4DA_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 4D-A disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase4da_test_"):
        raise RuntimeError("Use a newly named phase4da_test_ database")
    identities: list[tuple[object, ...]] = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
        (STOREFRONT_URL, "commerce_storefront_app"),
        (CART_URL, "commerce_cart_app"),
    ):
        validate_database_url("Phase 4D-A test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 4D-A database")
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
                        SELECT EXISTS (
                            SELECT 1 FROM pg_class object
                            JOIN pg_namespace namespace ON namespace.oid=object.relnamespace
                            WHERE namespace.nspname='public'
                              AND object.relkind IN ('r','p','v','m','f','S')
                        )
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
        raise RuntimeError("Phase 4D-A database identities differ")


async def _cart_objects_absent() -> bool:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            return not bool(
                await connection.scalar(
                    sa.text("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_class object
                            JOIN pg_namespace namespace ON namespace.oid=object.relnamespace
                            WHERE namespace.nspname='public'
                              AND object.relname LIKE 'cart_%'
                        )
                        """)
                )
            )
    finally:
        await engine.dispose()


async def _deferred_reservation_constraint_restored() -> bool:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            definition = await connection.scalar(
                sa.text("""
                    SELECT pg_get_constraintdef(constraint_record.oid)
                    FROM pg_constraint constraint_record
                    WHERE constraint_record.conname='ck_inventory_levels_reservations_deferred'
                    """)
            )
            cart_privileges = await connection.scalar(
                sa.text("""
                    SELECT count(*) FROM information_schema.role_column_grants
                    WHERE grantee='commerce_cart'
                    """)
            )
            return "reserved_quantity = 0" in str(definition) and cart_privileges == 0
    finally:
        await engine.dispose()


async def _remove_alembic_marker() -> None:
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
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        environment.setenv("AUTH_DATABASE_URL", AUTH_URL)
        environment.setenv("STOREFRONT_DATABASE_URL", STOREFRONT_URL)
        environment.setenv("CART_DATABASE_URL", CART_URL)
        environment.setenv("COMMERCE_ENVIRONMENT", "test")
        environment.setenv(
            "COMMERCE_TRUSTED_HOSTS",
            '["cart.example.com","foreign-cart.example.com","testserver"]',
        )
        get_settings.cache_clear()
        command.upgrade(_config(), "head")
        command.downgrade(_config(), "0017")
        assert asyncio.run(_cart_objects_absent())
        assert asyncio.run(_deferred_reservation_constraint_restored())
        command.upgrade(_config(), "head")
        try:
            yield
        finally:
            asyncio.run(dispose_session_factories())
            command.downgrade(_config(), "base")
            asyncio.run(_remove_alembic_marker())
            get_settings.cache_clear()


@pytest.fixture(scope="module")
def owner_engine(migrated_database: None) -> Iterator[AsyncEngine]:
    engine = create_async_engine(MIGRATION_URL, poolclass=NullPool)
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture(scope="module")
def cart_engine(migrated_database: None) -> Iterator[AsyncEngine]:
    engine = create_async_engine(CART_URL, poolclass=NullPool)
    yield engine
    asyncio.run(engine.dispose())


async def _public_product(
    session: AsyncSession,
    *,
    store: Store,
    actor: User,
    price_list: PriceList,
    slug: str,
    priced: bool = True,
    ready_media: bool = True,
    published: bool = True,
    variant_active: bool = True,
    scale: int = 0,
) -> tuple[Product, ProductVariant]:
    product = Product(store_id=store.id, name=slug.replace("-", " ").title(), slug=slug)
    session.add(product)
    await session.flush()
    if published:
        product.status = "active"
        product.published_at = datetime.now(UTC)
    variant = ProductVariant(
        store_id=store.id,
        product_id=product.id,
        combination_key="",
        sku=f"CART-{uuid4().hex[:12].upper()}",
        status="active" if variant_active else "draft",
        selling_unit_code="meter" if scale else "item",
        quantity_scale=scale,
        minimum_quantity=Decimal("0.25" if scale else "1"),
        quantity_step=Decimal("0.25" if scale else "1"),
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
                amount_minor=1000,
            )
        )
    if ready_media:
        asset = MediaAsset(
            store_id=store.id,
            created_by_user_id=actor.id,
            storage_provider="local",
            storage_key=f"{uuid4().hex}/{uuid4().hex}.png",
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
    return product, variant


async def _level(
    session: AsyncSession,
    store_id: UUID,
    product_id: UUID,
    variant_id: UUID,
    actor_id: UUID,
    *,
    code: str,
    priority: int,
    on_hand: int,
    backorder: bool = False,
    active: bool = True,
) -> InventoryLevel:
    location = InventoryLocation(
        store_id=store_id,
        code=code,
        name=code.title(),
        fulfillment_priority=priority,
    )
    session.add(location)
    await session.flush()
    if not active:
        location.status = "archived"
        location.archived_at = datetime.now(UTC)
    level = InventoryLevel(
        store_id=store_id,
        location_id=location.id,
        product_id=product_id,
        variant_id=variant_id,
        allow_backorder=backorder,
    )
    session.add(level)
    await session.flush()
    if on_hand:
        level.on_hand_quantity = on_hand
        level.version = 2
        session.add(
            InventoryMovement(
                store_id=store_id,
                location_id=location.id,
                product_id=product_id,
                variant_id=variant_id,
                inventory_level_id=level.id,
                movement_type="adjustment",
                quantity_delta=on_hand,
                resulting_on_hand_quantity=on_hand,
                resulting_level_version=2,
                reason_code="opening_stock",
                actor_user_id=actor_id,
            )
        )
        await session.flush()
    return level


@pytest.fixture(scope="module")
def seed(owner_engine: AsyncEngine) -> Seed:
    async def create() -> Seed:
        factory = async_sessionmaker(owner_engine, expire_on_commit=False)
        async with factory.begin() as session:
            actor = User(email=f"cart-{uuid4()}@example.com")
            store = Store(name="Cart Store", slug=f"cart-{uuid4().hex}")
            foreign = Store(name="Foreign Cart Store", slug=f"foreign-cart-{uuid4().hex}")
            session.add_all((actor, store, foreign))
            await session.flush()
            now = datetime.now(UTC)
            session.add_all(
                (
                    StoreDomain(
                        store_id=store.id,
                        hostname="cart.example.com",
                        is_primary=True,
                        verified_at=now,
                    ),
                    StoreDomain(
                        store_id=foreign.id,
                        hostname="foreign-cart.example.com",
                        is_primary=True,
                        verified_at=now,
                    ),
                )
            )
            price_lists: dict[UUID, PriceList] = {}
            for selected_store in (store, foreign):
                session.add(
                    StoreCurrencySettings(
                        store_id=selected_store.id,
                        default_currency_code="USD",
                        configured_by_user_id=actor.id,
                    )
                )
                price_list = PriceList(
                    store_id=selected_store.id,
                    currency_code="USD",
                    is_default=True,
                    created_by_user_id=actor.id,
                )
                session.add(price_list)
                price_lists[selected_store.id] = price_list
            await session.flush()
            product, variant = await _public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_lists[store.id],
                slug="split-item",
            )
            first = await _level(
                session,
                store.id,
                product.id,
                variant.id,
                actor.id,
                code="FIRST",
                priority=0,
                on_hand=2 * _UNIT,
            )
            second = await _level(
                session,
                store.id,
                product.id,
                variant.id,
                actor.id,
                code="SECOND",
                priority=10,
                on_hand=3 * _UNIT,
            )
            last_product, last_variant = await _public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_lists[store.id],
                slug="last-unit",
            )
            last_level = await _level(
                session,
                store.id,
                last_product.id,
                last_variant.id,
                actor.id,
                code="LAST",
                priority=0,
                on_hand=_UNIT,
            )
            rollback_product, rollback_variant = await _public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_lists[store.id],
                slug="rollback-item",
            )
            rollback_level = await _level(
                session,
                store.id,
                rollback_product.id,
                rollback_variant.id,
                actor.id,
                code="ROLLBACK",
                priority=0,
                on_hand=2 * _UNIT,
            )
            backorder_product, backorder_variant = await _public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_lists[store.id],
                slug="backorder-item",
            )
            backorder_level = await _level(
                session,
                store.id,
                backorder_product.id,
                backorder_variant.id,
                actor.id,
                code="BACKORDER",
                priority=0,
                on_hand=0,
                backorder=True,
            )
            scaled_product, scaled_variant = await _public_product(
                session,
                store=store,
                actor=actor,
                price_list=price_lists[store.id],
                slug="scaled-item",
                scale=2,
            )
            await _level(
                session,
                store.id,
                scaled_product.id,
                scaled_variant.id,
                actor.id,
                code="SCALED",
                priority=0,
                on_hand=2 * _UNIT,
            )
            foreign_product, foreign_variant = await _public_product(
                session,
                store=foreign,
                actor=actor,
                price_list=price_lists[foreign.id],
                slug="foreign-item",
            )
            await _level(
                session,
                foreign.id,
                foreign_product.id,
                foreign_variant.id,
                actor.id,
                code="FOREIGN",
                priority=0,
                on_hand=2 * _UNIT,
            )
            unavailable: list[UUID] = []
            for suffix, options in (
                ("draft", {"published": False}),
                ("unpriced", {"priced": False}),
                ("missing-media", {"ready_media": False}),
                ("inactive-variant", {"variant_active": False}),
            ):
                invalid_product, invalid_variant = await _public_product(
                    session,
                    store=store,
                    actor=actor,
                    price_list=price_lists[store.id],
                    slug=f"invalid-{suffix}",
                    **options,
                )
                await _level(
                    session,
                    store.id,
                    invalid_product.id,
                    invalid_variant.id,
                    actor.id,
                    code=f"BAD{len(unavailable)}",
                    priority=0,
                    on_hand=_UNIT,
                )
                unavailable.append(invalid_variant.id)
            session.add(
                Promotion(
                    store_id=store.id,
                    name="Cart coupon",
                    promotion_type="percentage",
                    status="active",
                    currency_code="USD",
                    percentage_basis_points=1000,
                    starts_at=now - timedelta(days=1),
                    ends_at=now + timedelta(days=1),
                    coupon_code="SAVE10",
                    created_by_user_id=actor.id,
                )
            )
            return Seed(
                store_id=store.id,
                foreign_store_id=foreign.id,
                actor_id=actor.id,
                variant_id=variant.id,
                product_id=product.id,
                first_level_id=first.id,
                second_level_id=second.id,
                last_unit_variant_id=last_variant.id,
                last_unit_level_id=last_level.id,
                rollback_variant_id=rollback_variant.id,
                rollback_level_id=rollback_level.id,
                backorder_variant_id=backorder_variant.id,
                backorder_level_id=backorder_level.id,
                scaled_variant_id=scaled_variant.id,
                foreign_variant_id=foreign_variant.id,
                unavailable_variant_ids=tuple(unavailable),
            )

    return asyncio.run(create())


async def _new_cart(engine: AsyncEngine, store_id: UUID) -> tuple[str, str, int, UUID]:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as session:
        access = await CartService(session, _settings(), AvailableStorage()).get_or_create(
            store_id, None, None
        )
        assert access.cart_token is not None and access.csrf_token is not None
        cart_id = await session.scalar(
            sa.select(Cart.id).where(Cart.token_digest == cart_secret_digest(access.cart_token))
        )
        assert cart_id is not None
        return access.cart_token, access.csrf_token, access.response.version, cart_id


async def _seed_reservation_state(
    owner_engine: AsyncEngine,
    seed: Seed,
    *,
    item_quantity: int,
    active_quantity: int = 0,
    expired_quantity: int = 0,
    hold_elapsed: bool = False,
    variant_id: UUID | None = None,
    level_id: UUID | None = None,
) -> tuple[str, str, int, UUID, UUID, int, datetime]:
    selected_variant = variant_id or seed.backorder_variant_id
    selected_level = level_id or seed.backorder_level_id
    token = uuid4().hex + "t" * 11
    csrf = uuid4().hex + "c" * 11
    now = datetime.now(UTC)
    async with async_sessionmaker(owner_engine, expire_on_commit=False).begin() as session:
        level = await session.get(InventoryLevel, selected_level)
        assert level is not None and level.variant_id == selected_variant
        reserved_before = level.reserved_quantity
        cart = Cart(
            store_id=seed.store_id,
            token_digest=cart_secret_digest(token),
            csrf_token_digest=cart_secret_digest(csrf),
            currency_code="USD",
            created_at=now - timedelta(hours=3),
            updated_at=now - timedelta(hours=3),
            expires_at=now + timedelta(days=1),
            reservation_hold_until=(
                now - timedelta(minutes=1) if hold_elapsed else now + timedelta(hours=2)
            ),
        )
        session.add(cart)
        await session.flush()
        item = CartItem(
            store_id=seed.store_id,
            cart_id=cart.id,
            product_id=level.product_id,
            variant_id=selected_variant,
            quantity=item_quantity,
            unit_price_minor=1000,
            currency_code="USD",
            added_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=2),
        )
        session.add(item)
        await session.flush()
        if expired_quantity:
            session.add(
                InventoryReservation(
                    store_id=seed.store_id,
                    cart_id=cart.id,
                    cart_item_id=item.id,
                    product_id=level.product_id,
                    variant_id=selected_variant,
                    location_id=level.location_id,
                    inventory_level_id=selected_level,
                    quantity=expired_quantity,
                    status="expired",
                    reserved_at=now - timedelta(hours=2),
                    expires_at=now - timedelta(hours=1),
                    released_at=now - timedelta(hours=1),
                    release_reason="expired",
                )
            )
        if active_quantity:
            session.add(
                InventoryReservation(
                    store_id=seed.store_id,
                    cart_id=cart.id,
                    cart_item_id=item.id,
                    product_id=level.product_id,
                    variant_id=selected_variant,
                    location_id=level.location_id,
                    inventory_level_id=selected_level,
                    quantity=active_quantity,
                    reserved_at=now - timedelta(minutes=2),
                    expires_at=(
                        now - timedelta(seconds=1) if hold_elapsed else now + timedelta(minutes=10)
                    ),
                )
            )
            level.reserved_quantity += active_quantity
        await session.flush()
        return (
            token,
            csrf,
            cart.version,
            cart.id,
            item.id,
            reserved_before,
            cart.reservation_hold_until,
        )


@pytest.mark.asyncio
async def test_schema_metadata_roles_and_exact_privileges(
    owner_engine: AsyncEngine, cart_engine: AsyncEngine, seed: Seed
) -> None:
    async with owner_engine.connect() as connection:
        differences = await connection.run_sync(
            lambda sync_connection: compare_metadata(
                MigrationContext.configure(sync_connection), Base.metadata
            )
        )
        assert differences == []
        roles = {
            row.rolname: row
            for row in (
                await connection.execute(
                    sa.text("""
                        SELECT rolname, rolcanlogin, rolinherit, rolsuper, rolcreatedb,
                               rolcreaterole, rolreplication, rolbypassrls
                        FROM pg_roles
                        WHERE rolname IN ('commerce_cart','commerce_cart_app')
                        """)
                )
            )
        }
        assert roles["commerce_cart"].rolcanlogin is False
        assert roles["commerce_cart_app"].rolcanlogin is True
        assert roles["commerce_cart_app"].rolinherit is True
        for role in roles.values():
            assert not any(
                (
                    role.rolsuper,
                    role.rolcreatedb,
                    role.rolcreaterole,
                    role.rolreplication,
                    role.rolbypassrls,
                )
            )
        memberships = (
            (
                await connection.execute(
                    sa.text("""
                    SELECT granted.rolname, member.rolname, membership.admin_option
                    FROM pg_auth_members membership
                    JOIN pg_roles granted ON granted.oid=membership.roleid
                    JOIN pg_roles member ON member.oid=membership.member
                    WHERE member.rolname='commerce_cart_app'
                    """)
                )
            )
            .tuples()
            .all()
        )
        assert memberships == [("commerce_cart", "commerce_cart_app", False)]
        assert not await connection.scalar(
            sa.text(
                "SELECT has_database_privilege('commerce_cart_app', current_database(), 'CREATE')"
            )
        )
        assert not await connection.scalar(
            sa.text(
                "SELECT has_database_privilege('commerce_cart_app', current_database(), 'TEMP')"
            )
        )
        assert await connection.scalar(
            sa.text("SELECT has_schema_privilege('commerce_cart_app', 'public', 'USAGE')")
        )
        assert not await connection.scalar(
            sa.text("SELECT has_schema_privilege('commerce_cart_app', 'public', 'CREATE')")
        )
        table_privileges = {
            (row.table_name, row.privilege_type)
            for row in (
                await connection.execute(
                    sa.text("""
                        SELECT table_name, privilege_type
                        FROM information_schema.role_table_grants
                        WHERE grantee='commerce_cart'
                        """)
                )
            )
        }
        assert table_privileges == {
            ("carts", "SELECT"),
            ("carts", "INSERT"),
            ("cart_items", "SELECT"),
            ("cart_items", "INSERT"),
            ("inventory_reservations", "SELECT"),
            ("inventory_reservations", "INSERT"),
            ("cart_events", "INSERT"),
            ("cart_idempotency_records", "SELECT"),
            ("cart_idempotency_records", "INSERT"),
            ("cart_active_promotions", "SELECT"),
            ("cart_current_promotion_scopes", "SELECT"),
        }
        business_column_selects: dict[str, set[str]] = {}
        for table_name, column_name in (
            await connection.execute(
                sa.text("""
                    SELECT table_name, column_name
                    FROM information_schema.role_column_grants
                    WHERE grantee='commerce_cart' AND privilege_type='SELECT'
                      AND table_name NOT LIKE 'cart_%'
                      AND table_name <> 'inventory_reservations'
                    """)
            )
        ).tuples():
            business_column_selects.setdefault(table_name, set()).add(column_name)
        assert business_column_selects == {
            "products": {"store_id", "id", "name", "slug", "status", "deleted_at", "published_at"},
            "product_variants": {
                "store_id",
                "product_id",
                "id",
                "status",
                "deleted_at",
                "minimum_quantity",
                "quantity_step",
                "quantity_scale",
            },
            "product_variant_prices": {
                "store_id",
                "product_id",
                "product_variant_id",
                "price_list_id",
                "amount_minor",
            },
            "price_lists": {
                "store_id",
                "id",
                "currency_code",
                "status",
                "is_default",
                "archived_at",
            },
            "store_currency_settings": {"store_id", "default_currency_code"},
            "product_media_assignments": {
                "store_id",
                "product_id",
                "asset_id",
                "is_primary",
                "alt_text",
                "removed_at",
            },
            "media_assets": {
                "store_id",
                "id",
                "status",
                "archived_at",
                "storage_key",
                "byte_size",
                "checksum_sha256",
                "mime_type",
                "width",
                "height",
            },
            "product_options": {
                "store_id",
                "product_id",
                "id",
                "status",
                "display_name",
                "sort_position",
            },
            "product_option_values": {
                "store_id",
                "product_id",
                "id",
                "option_id",
                "status",
                "display_name",
                "sort_position",
            },
            "product_variant_values": {"store_id", "product_id", "variant_id", "value_id"},
            "product_category_assignments": {"store_id", "product_id", "category_id", "removed_at"},
            "product_collection_assignments": {
                "store_id",
                "product_id",
                "collection_id",
                "removed_at",
            },
            "inventory_locations": {"store_id", "id", "status", "fulfillment_priority"},
            "inventory_levels": {
                "store_id",
                "id",
                "location_id",
                "product_id",
                "variant_id",
                "on_hand_quantity",
                "reserved_quantity",
                "safety_stock_quantity",
                "allow_backorder",
            },
        }
        update_columns: dict[str, set[str]] = {}
        for table_name, column_name in (
            await connection.execute(
                sa.text("""
                    SELECT table_name, column_name
                    FROM information_schema.role_column_grants
                    WHERE grantee='commerce_cart' AND privilege_type='UPDATE'
                    """)
            )
        ).tuples():
            update_columns.setdefault(table_name, set()).add(column_name)
        assert update_columns == {
            "carts": {
                "csrf_token_digest",
                "status",
                "coupon_code",
                "version",
                "updated_at",
                "terminal_at",
                "reservation_hold_until",
            },
            "cart_items": {
                "quantity",
                "unit_price_minor",
                "status",
                "updated_at",
                "removed_at",
                "removal_reason",
            },
            "inventory_reservations": {
                "status",
                "expires_at",
                "released_at",
                "release_reason",
            },
        }
        assert not await connection.scalar(
            sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.role_table_grants
                    WHERE grantee='commerce_cart_app'
                    UNION ALL
                    SELECT 1 FROM information_schema.role_column_grants
                    WHERE grantee='commerce_cart_app'
                )
                """)
        )
        forbidden_tables = (
            "users",
            "admin_credentials",
            "admin_sessions",
            "audit_logs",
            "store_memberships",
            "platform_role_assignments",
            "promotions",
            "promotion_scope_assignments",
            "inventory_movements",
            "inventory_operations",
        )
        for table in forbidden_tables:
            assert not await connection.scalar(
                sa.text("SELECT has_table_privilege('commerce_cart_app', :table, 'SELECT')"),
                {"table": table},
            )
        for privilege in ("DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            assert not await connection.scalar(
                sa.text("SELECT has_table_privilege('commerce_cart_app', 'carts', :privilege)"),
                {"privilege": privilege},
            )
        assert not await connection.scalar(
            sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_class object
                    JOIN pg_roles owner ON owner.oid=object.relowner
                    WHERE owner.rolname IN ('commerce_cart','commerce_cart_app')
                )
                """)
        )
        assert not await connection.scalar(
            sa.text("""
                SELECT coalesce(bool_or(
                    CASE WHEN object.relkind='S' THEN has_sequence_privilege(
                        'commerce_cart_app', object.oid, 'USAGE'
                    ) ELSE false END
                ), false)
                FROM pg_class object
                """)
        )
        executable = set(
            (
                await connection.execute(
                    sa.text("""
                        SELECT function.oid::regprocedure::text
                        FROM pg_proc function
                        JOIN pg_namespace namespace ON namespace.oid=function.pronamespace
                        WHERE namespace.nspname='public'
                          AND has_function_privilege(
                              'commerce_cart_app', function.oid, 'EXECUTE'
                          )
                        ORDER BY 1
                        """)
                )
            ).scalars()
        )
        assert executable == {
            "cart_adjust_inventory_level(uuid,uuid,bigint)",
            "cart_lock_inventory_levels(uuid,uuid)",
            "cart_lock_variant(uuid,uuid)",
        }
        function_owners = set(
            (
                await connection.execute(
                    sa.text("""
                        SELECT owner.rolname
                        FROM pg_proc function
                        JOIN pg_namespace namespace ON namespace.oid=function.pronamespace
                        JOIN pg_roles owner ON owner.oid=function.proowner
                        WHERE namespace.nspname='public'
                          AND function.proname LIKE 'cart_%'
                        """)
                )
            ).scalars()
        )
        assert function_owners == {"commerce_migration"}
        assert not await connection.scalar(
            sa.text("""
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_proc function
                    JOIN pg_namespace namespace ON namespace.oid=function.pronamespace
                    CROSS JOIN LATERAL aclexplode(
                        coalesce(function.proacl, acldefault('f', function.proowner))
                    ) privilege
                    WHERE namespace.nspname='public'
                      AND function.proname LIKE 'cart_%'
                      AND privilege.grantee=0
                      AND privilege.privilege_type='EXECUTE'
                )
                """)
        )
        for role in (
            "commerce_auth",
            "commerce_runtime",
            "commerce_storefront",
            "commerce_storefront_app",
        ):
            assert not await connection.scalar(
                sa.text("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_proc function
                        JOIN pg_namespace namespace ON namespace.oid=function.pronamespace
                        WHERE namespace.nspname='public'
                          AND function.proname LIKE 'cart_%'
                          AND has_function_privilege(:role, function.oid, 'EXECUTE')
                    )
                    """),
                {"role": role},
            )
        for role in (
            "commerce_auth",
            "commerce_runtime",
            "commerce_storefront",
            "commerce_storefront_app",
        ):
            for table in (
                "carts",
                "cart_items",
                "inventory_reservations",
                "cart_events",
                "cart_idempotency_records",
                "cart_active_promotions",
                "cart_current_promotion_scopes",
            ):
                for privilege in (
                    "SELECT",
                    "INSERT",
                    "UPDATE",
                    "DELETE",
                    "TRUNCATE",
                    "REFERENCES",
                    "TRIGGER",
                ):
                    assert not await connection.scalar(
                        sa.text("SELECT has_table_privilege(:role, :table, :privilege)"),
                        {"role": role, "table": table, "privilege": privilege},
                    )
        assert not await connection.scalar(
            sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.table_privileges
                    WHERE grantee='PUBLIC' AND table_name LIKE 'cart%'
                    UNION ALL
                    SELECT 1 FROM information_schema.column_privileges
                    WHERE grantee='PUBLIC' AND table_name LIKE 'cart%'
                )
                """)
        )
        approved_view_columns = {
            "cart_active_promotions": {
                "id",
                "store_id",
                "promotion_type",
                "priority",
                "stackable",
                "eligibility_mode",
                "reward_scope_mode",
                "currency_code",
                "percentage_basis_points",
                "fixed_amount_minor",
                "buy_quantity",
                "get_quantity",
                "minimum_qualifying_quantity",
                "minimum_subtotal_minor",
                "maximum_discounted_units",
                "maximum_discount_amount_minor",
                "coupon_code",
                "starts_at",
                "ends_at",
            },
            "cart_current_promotion_scopes": {
                "id",
                "store_id",
                "promotion_id",
                "scope_role",
                "scope_type",
                "product_id",
                "variant_id",
                "category_id",
                "collection_id",
            },
        }
        for view, expected in approved_view_columns.items():
            columns = set(
                (
                    await connection.execute(
                        sa.text("""
                            SELECT column_name FROM information_schema.columns
                            WHERE table_schema='public' AND table_name=:view
                            """),
                        {"view": view},
                    )
                ).scalars()
            )
            assert columns == expected
    async with cart_engine.connect() as connection:
        assert await connection.scalar(sa.text("SELECT current_user")) == "commerce_cart_app"
        with pytest.raises(DBAPIError):
            await connection.execute(sa.text("SELECT * FROM cart_events"))
        await connection.rollback()
        with pytest.raises(DBAPIError):
            await connection.execute(sa.text("SELECT * FROM promotions"))
        await connection.rollback()
        with pytest.raises(DBAPIError):
            await connection.execute(
                sa.text("UPDATE inventory_levels SET reserved_quantity=0 WHERE id=:id"),
                {"id": seed.first_level_id},
            )


@pytest.mark.asyncio
async def test_cart_flow_multi_location_noop_idempotency_and_coupon(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, cart_id = await _new_cart(cart_engine, seed.store_id)
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    async with factory.begin() as session:
        added = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.variant_id,
            quantity=Decimal("1"),
            idempotency_key="cart-add-first-0001",
        )
    assert added.version == version + 1
    async with factory.begin() as session:
        merged = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=added.version,
            variant_id=seed.variant_id,
            quantity=Decimal("2"),
            idempotency_key="cart-add-merge-0001",
        )
    assert len(merged.lines) == 1 and merged.lines[0].quantity == Decimal("3")
    assert merged.subtotal_minor == 3000 and merged.total_minor == 3000
    async with owner_engine.connect() as connection:
        active = dict(
            (
                await connection.execute(
                    sa.text("""
                        SELECT inventory_level_id, quantity
                        FROM inventory_reservations
                        WHERE cart_id=:cart_id AND status='active'
                        """),
                    {"cart_id": cart_id},
                )
            )
            .tuples()
            .all()
        )
        assert active == {seed.first_level_id: 2 * _UNIT, seed.second_level_id: _UNIT}
    item_id = merged.lines[0].id
    async with factory.begin() as session:
        decreased = await CartService(session, _settings(), AvailableStorage()).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=merged.version,
            item_id=item_id,
            quantity=Decimal("1"),
            idempotency_key="cart-change-down-01",
        )
    async with owner_engine.connect() as connection:
        before = (
            await connection.execute(
                sa.text("""
                    SELECT
                        (SELECT count(*) FROM cart_events WHERE cart_id=:cart_id),
                        (SELECT count(*) FROM inventory_reservations WHERE cart_id=:cart_id),
                        (SELECT count(*) FROM cart_idempotency_records WHERE cart_id=:cart_id)
                    """),
                {"cart_id": cart_id},
            )
        ).one()
    async with factory.begin() as session:
        noop = await CartService(session, _settings(), AvailableStorage()).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=decreased.version,
            item_id=item_id,
            quantity=Decimal("1.0"),
            idempotency_key="cart-change-noop-01",
        )
    assert noop.version == decreased.version
    async with factory.begin() as session:
        replay = await CartService(session, _settings(), AvailableStorage()).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=decreased.version,
            item_id=item_id,
            quantity=Decimal("1.00"),
            idempotency_key="cart-change-noop-01",
        )
    assert replay == noop
    async with owner_engine.connect() as connection:
        after = (
            await connection.execute(
                sa.text("""
                    SELECT
                        (SELECT count(*) FROM cart_events WHERE cart_id=:cart_id),
                        (SELECT count(*) FROM inventory_reservations WHERE cart_id=:cart_id),
                        (SELECT count(*) FROM cart_idempotency_records WHERE cart_id=:cart_id)
                    """),
                {"cart_id": cart_id},
            )
        ).one()
        assert after[0] == before[0]
        assert after[1] == before[1]
        assert after[2] == before[2] + 1
    with pytest.raises(CartIdempotencyConflictError):
        async with factory.begin() as session:
            await CartService(session, _settings(), AvailableStorage()).change_item(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=decreased.version,
                item_id=item_id,
                quantity=Decimal("2"),
                idempotency_key="cart-change-noop-01",
            )
    async with factory.begin() as session:
        coupon = await CartService(session, _settings(), AvailableStorage()).apply_coupon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=noop.version,
            coupon_code="SAVE10",
            idempotency_key="cart-coupon-add-001",
        )
    assert coupon.discount_minor == 100 and coupon.total_minor == 900
    assert coupon.promotions[0].kind == "percentage"
    async with factory.begin() as session:
        without_coupon = await CartService(session, _settings(), AvailableStorage()).remove_coupon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=coupon.version,
            idempotency_key="cart-coupon-remove-1",
        )
    assert without_coupon.discount_minor == 0 and without_coupon.coupon_code is None
    async with factory.begin() as session:
        removed = await CartService(session, _settings(), AvailableStorage()).remove_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=without_coupon.version,
            item_id=item_id,
            idempotency_key="cart-remove-item-001",
        )
    assert removed.lines == [] and removed.total_minor == 0
    async with owner_engine.connect() as connection:
        assert (
            await connection.scalar(
                sa.text(
                    "SELECT sum(reserved_quantity) FROM inventory_levels WHERE store_id=:store"
                ),
                {"store": seed.store_id},
            )
            == 0
        )
        assert (
            await connection.scalar(
                sa.text("SELECT status FROM cart_items WHERE id=:item"), {"item": item_id}
            )
            == "removed"
        )


@pytest.mark.asyncio
async def test_authority_cross_store_quantity_backorder_and_stale_conflicts(
    cart_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, _cart_id = await _new_cart(cart_engine, seed.store_id)
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    for index, variant_id in enumerate((seed.foreign_variant_id, *seed.unavailable_variant_ids)):
        with pytest.raises(CartNotFoundError):
            async with factory.begin() as session:
                await CartService(session, _settings(), AvailableStorage()).add_item(
                    store_id=seed.store_id,
                    cart_token=token,
                    csrf_token=csrf,
                    version=version,
                    variant_id=variant_id,
                    quantity=Decimal("1"),
                    idempotency_key=f"cart-denied-{index:08d}",
                )
    with pytest.raises(CartValidationError):
        async with factory.begin() as session:
            await CartService(session, _settings(), AvailableStorage()).add_item(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=version,
                variant_id=seed.scaled_variant_id,
                quantity=Decimal("0.3"),
                idempotency_key="cart-invalid-step-01",
            )
    async with factory.begin() as session:
        backordered = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.backorder_variant_id,
            quantity=Decimal("2"),
            idempotency_key="cart-backorder-0001",
        )
    assert backordered.lines[0].availability == "backorder"
    with pytest.raises(CartConflictError):
        async with factory.begin() as session:
            await CartService(session, _settings(), AvailableStorage()).clear(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=version,
                idempotency_key="cart-stale-clear-01",
            )


@pytest.mark.asyncio
async def test_concurrent_last_unit_has_exactly_one_winner(
    cart_engine: AsyncEngine, seed: Seed
) -> None:
    first = await _new_cart(cart_engine, seed.store_id)
    second = await _new_cart(cart_engine, seed.store_id)
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)

    async def attempt(identity: tuple[str, str, int, UUID], key: str) -> bool:
        try:
            async with factory.begin() as session:
                await CartService(session, _settings(), AvailableStorage()).add_item(
                    store_id=seed.store_id,
                    cart_token=identity[0],
                    csrf_token=identity[1],
                    version=identity[2],
                    variant_id=seed.last_unit_variant_id,
                    quantity=Decimal("1"),
                    idempotency_key=key,
                )
            return True
        except CartInventoryUnavailableError:
            return False

    results = await asyncio.gather(
        attempt(first, "cart-concurrent-one"),
        attempt(second, "cart-concurrent-two"),
    )
    assert sorted(results) == [False, True]


@pytest.mark.asyncio
async def test_refresh_clear_and_abandon_release_exactly_and_replay_safely(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    token, csrf, version, clear_cart_id = await _new_cart(cart_engine, seed.store_id)
    async with factory.begin() as session:
        added = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.rollback_variant_id,
            quantity=Decimal("1"),
            idempotency_key="cart-clear-add-0001",
        )
    async with factory.begin() as session:
        refreshed = await CartService(session, _settings(), AvailableStorage()).refresh(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=added.version,
            idempotency_key="cart-refresh-test01",
        )
    assert refreshed.version >= added.version
    async with factory.begin() as session:
        cleared = await CartService(session, _settings(), AvailableStorage()).clear(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=refreshed.version,
            idempotency_key="cart-clear-test-001",
        )
    assert cleared.lines == []

    abandon_token, abandon_csrf, abandon_version, abandon_cart_id = await _new_cart(
        cart_engine, seed.store_id
    )
    async with factory.begin() as session:
        abandon_added = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=abandon_token,
            csrf_token=abandon_csrf,
            version=abandon_version,
            variant_id=seed.rollback_variant_id,
            quantity=Decimal("1"),
            idempotency_key="cart-abandon-add-01",
        )
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=abandon_token,
            csrf_token=abandon_csrf,
            version=abandon_added.version,
            idempotency_key="cart-abandon-test01",
        )
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=abandon_token,
            csrf_token=abandon_csrf,
            version=abandon_added.version,
            idempotency_key="cart-abandon-test01",
        )
    async with owner_engine.connect() as connection:
        statuses = (
            await connection.execute(
                sa.text("""
                    SELECT status,
                           (SELECT count(*) FROM inventory_reservations
                            WHERE cart_id=:cart AND status='active')
                    FROM carts WHERE id=:cart
                    """),
                {"cart": abandon_cart_id},
            )
        ).one()
        assert tuple(statuses) == ("abandoned", 0)
        assert (
            await connection.scalar(
                sa.text("""
                SELECT count(*) FROM inventory_reservations
                WHERE cart_id=:cart AND status='active'
                """),
                {"cart": clear_cart_id},
            )
            == 0
        )


@pytest.mark.asyncio
async def test_injected_failure_rolls_back_every_cart_side_effect(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, csrf, version, cart_id = await _new_cart(cart_engine, seed.store_id)
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    with pytest.raises(RuntimeError, match="injected"):
        async with factory.begin() as session:
            service = CartService(session, _settings(), AvailableStorage())
            original = service._finish

            async def fail_after_finish(*args: object, **kwargs: object) -> object:
                await original(*args, **kwargs)  # type: ignore[arg-type]
                raise RuntimeError("injected post-mutation failure")

            monkeypatch.setattr(service, "_finish", fail_after_finish)
            await service.add_item(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=version,
                variant_id=seed.rollback_variant_id,
                quantity=Decimal("1"),
                idempotency_key="cart-rollback-test-1",
            )
    async with owner_engine.connect() as connection:
        row = (
            await connection.execute(
                sa.text("""
                    SELECT
                        (SELECT version FROM carts WHERE id=:cart),
                        (SELECT count(*) FROM cart_items WHERE cart_id=:cart),
                        (SELECT count(*) FROM inventory_reservations WHERE cart_id=:cart),
                        (SELECT count(*) FROM cart_events WHERE cart_id=:cart),
                        (SELECT count(*) FROM cart_idempotency_records WHERE cart_id=:cart),
                        (SELECT reserved_quantity FROM inventory_levels WHERE id=:level)
                    """),
                {"cart": cart_id, "level": seed.rollback_level_id},
            )
        ).one()
        assert tuple(row) == (1, 0, 0, 1, 0, 0)


@pytest.mark.asyncio
async def test_cleanup_expiry_is_historical_bounded_and_idempotent(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    now = datetime.now(UTC)
    token = "x" * 43
    csrf = "y" * 43
    async with async_sessionmaker(owner_engine, expire_on_commit=False).begin() as session:
        cart = Cart(
            store_id=seed.store_id,
            token_digest=cart_secret_digest(token),
            csrf_token_digest=cart_secret_digest(csrf),
            currency_code="USD",
            created_at=now - timedelta(days=2),
            updated_at=now - timedelta(days=2),
            expires_at=now + timedelta(days=1),
            reservation_hold_until=now + timedelta(hours=1),
        )
        session.add(cart)
        await session.flush()
        level = await session.get(InventoryLevel, seed.backorder_level_id)
        assert level is not None
        reserved_before = level.reserved_quantity
        item = CartItem(
            store_id=seed.store_id,
            cart_id=cart.id,
            product_id=level.product_id,
            variant_id=seed.backorder_variant_id,
            quantity=_UNIT,
            unit_price_minor=1000,
            currency_code="USD",
            added_at=now - timedelta(hours=2),
            updated_at=now - timedelta(hours=2),
        )
        session.add(item)
        await session.flush()
        session.add(
            InventoryReservation(
                store_id=seed.store_id,
                cart_id=cart.id,
                cart_item_id=item.id,
                product_id=level.product_id,
                variant_id=seed.backorder_variant_id,
                location_id=level.location_id,
                inventory_level_id=seed.backorder_level_id,
                quantity=_UNIT,
                reserved_at=now - timedelta(hours=2),
                expires_at=now - timedelta(hours=1),
            )
        )
        level.reserved_quantity += _UNIT
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    async with factory.begin() as session:
        first = await CartService(session, _settings(), AvailableStorage()).cleanup_expired(
            store_id=seed.store_id, limit=10
        )
    assert first.reservations_expired == 1
    async with factory.begin() as session:
        second = await CartService(session, _settings(), AvailableStorage()).cleanup_expired(
            store_id=seed.store_id, limit=10
        )
    assert second.reservations_expired == 0
    async with owner_engine.connect() as connection:
        reservation = (
            await connection.execute(
                sa.text("""
                    SELECT status, release_reason FROM inventory_reservations
                    WHERE cart_id=:cart
                    """),
                {"cart": cart.id},
            )
        ).one()
        assert tuple(reservation) == ("expired", "expired")
        assert (
            await connection.scalar(
                sa.text("SELECT reserved_quantity FROM inventory_levels WHERE id=:level"),
                {"level": seed.backorder_level_id},
            )
            == reserved_before
        )


@pytest.mark.asyncio
async def test_expired_reservations_do_not_block_remove_clear_or_abandon(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    for index, operation in enumerate(("remove", "clear", "abandon")):
        (
            token,
            csrf,
            version,
            cart_id,
            item_id,
            reserved_before,
            _hold,
        ) = await _seed_reservation_state(
            owner_engine,
            seed,
            item_quantity=_UNIT,
            expired_quantity=_UNIT,
        )
        async with factory.begin() as session:
            service = CartService(session, _settings(), AvailableStorage())
            if operation == "remove":
                response = await service.remove_item(
                    store_id=seed.store_id,
                    cart_token=token,
                    csrf_token=csrf,
                    version=version,
                    item_id=item_id,
                    idempotency_key=f"expired-remove-{index:04d}",
                )
                assert response.lines == []
            elif operation == "clear":
                response = await service.clear(
                    store_id=seed.store_id,
                    cart_token=token,
                    csrf_token=csrf,
                    version=version,
                    idempotency_key=f"expired-clear-{index:05d}",
                )
                assert response.lines == []
            else:
                await service.abandon(
                    store_id=seed.store_id,
                    cart_token=token,
                    csrf_token=csrf,
                    version=version,
                    idempotency_key=f"expired-abandon-{index:03d}",
                )
        async with owner_engine.connect() as connection:
            row = (
                await connection.execute(
                    sa.text("""
                        SELECT item.status, cart.status,
                               (SELECT count(*) FROM inventory_reservations
                                WHERE cart_id=:cart AND status='active'),
                               (SELECT reserved_quantity FROM inventory_levels WHERE id=:level)
                        FROM cart_items item JOIN carts cart ON cart.id=item.cart_id
                        WHERE item.id=:item
                        """),
                    {
                        "cart": cart_id,
                        "item": item_id,
                        "level": seed.backorder_level_id,
                    },
                )
            ).one()
            assert row[0] == "removed"
            assert row[1] == ("abandoned" if operation == "abandon" else "active")
            assert row[2:] == (0, reserved_before)


@pytest.mark.asyncio
async def test_expired_and_partial_reservations_reconcile_to_the_complete_target(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)

    token, csrf, version, cart_id, item_id, baseline, _hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=2 * _UNIT,
        expired_quantity=2 * _UNIT,
    )
    async with factory.begin() as session:
        decreased = await CartService(session, _settings(), AvailableStorage()).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            item_id=item_id,
            quantity=Decimal("1"),
            idempotency_key="expired-decrease-0001",
        )
    async with owner_engine.connect() as connection:
        assert (
            await connection.scalar(
                sa.text(
                    "SELECT coalesce(sum(quantity),0) FROM inventory_reservations "
                    "WHERE cart_id=:cart AND status='active'"
                ),
                {"cart": cart_id},
            )
            == _UNIT
        )
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=decreased.version,
            idempotency_key="expired-decrease-cleanup",
        )

    token, csrf, version, cart_id, _item_id, baseline, _hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=_UNIT,
        expired_quantity=_UNIT,
    )
    async with factory.begin() as session:
        increased = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.backorder_variant_id,
            quantity=Decimal("1"),
            idempotency_key="expired-increase-0001",
        )
    assert increased.lines[0].quantity == Decimal("2")
    async with owner_engine.connect() as connection:
        assert (
            await connection.scalar(
                sa.text(
                    "SELECT sum(quantity) FROM inventory_reservations "
                    "WHERE cart_id=:cart AND status='active'"
                ),
                {"cart": cart_id},
            )
            == 2 * _UNIT
        )
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=increased.version,
            idempotency_key="expired-increase-cleanup",
        )

    token, csrf, version, cart_id, item_id, baseline, _hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=3 * _UNIT,
        active_quantity=_UNIT,
    )
    async with factory.begin() as session:
        partially_reconciled = await CartService(
            session, _settings(), AvailableStorage()
        ).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            item_id=item_id,
            quantity=Decimal("2"),
            idempotency_key="partial-reconcile-0001",
        )
    async with factory.begin() as session:
        exactly_released = await CartService(session, _settings(), AvailableStorage()).change_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=partially_reconciled.version,
            item_id=item_id,
            quantity=Decimal("1"),
            idempotency_key="partial-reconcile-0002",
        )
    async with owner_engine.connect() as connection:
        row = (
            await connection.execute(
                sa.text("""
                    SELECT coalesce(sum(quantity),0),
                           (SELECT reserved_quantity FROM inventory_levels WHERE id=:level)
                    FROM inventory_reservations
                    WHERE cart_id=:cart AND status='active'
                    """),
                {"cart": cart_id, "level": seed.backorder_level_id},
            )
        ).one()
        assert tuple(row) == (_UNIT, baseline + _UNIT)
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=exactly_released.version,
            idempotency_key="partial-reconcile-cleanup",
        )


@pytest.mark.asyncio
async def test_failed_complete_reconciliation_rolls_back_every_side_effect(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, cart_id, item_id, baseline, old_hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=3 * _UNIT,
        expired_quantity=3 * _UNIT,
        variant_id=seed.rollback_variant_id,
        level_id=seed.rollback_level_id,
    )
    async with owner_engine.connect() as connection:
        before = (
            await connection.execute(
                sa.text("""
                    SELECT cart.version, cart.reservation_hold_until, item.quantity,
                           (SELECT count(*) FROM inventory_reservations WHERE cart_id=:cart),
                           (SELECT count(*) FROM cart_events WHERE cart_id=:cart),
                           (SELECT count(*) FROM cart_idempotency_records WHERE cart_id=:cart)
                    FROM carts cart JOIN cart_items item ON item.cart_id=cart.id
                    WHERE cart.id=:cart
                    """),
                {"cart": cart_id},
            )
        ).one()
    with pytest.raises(CartInventoryUnavailableError):
        async with async_sessionmaker(cart_engine, expire_on_commit=False).begin() as session:
            await CartService(session, _settings(), AvailableStorage()).change_item(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=version,
                item_id=item_id,
                quantity=Decimal("3"),
                idempotency_key="failed-reconcile-0001",
            )
    async with owner_engine.connect() as connection:
        after = (
            await connection.execute(
                sa.text("""
                    SELECT cart.version, cart.reservation_hold_until, item.quantity,
                           (SELECT count(*) FROM inventory_reservations WHERE cart_id=:cart),
                           (SELECT count(*) FROM cart_events WHERE cart_id=:cart),
                           (SELECT count(*) FROM cart_idempotency_records WHERE cart_id=:cart)
                    FROM carts cart JOIN cart_items item ON item.cart_id=cart.id
                    WHERE cart.id=:cart
                    """),
                {"cart": cart_id},
            )
        ).one()
        assert tuple(after) == tuple(before)
        assert after.reservation_hold_until == old_hold
        assert (
            await connection.scalar(
                sa.text("SELECT reserved_quantity FROM inventory_levels WHERE id=:level"),
                {"level": seed.rollback_level_id},
            )
            == baseline
        )


@pytest.mark.asyncio
async def test_exhausted_hold_cycle_requires_explicit_bounded_renewal(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, cart_id, _item_id, baseline, old_hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=_UNIT,
        expired_quantity=_UNIT,
        hold_elapsed=True,
    )
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    async with factory.begin() as session:
        read = await CartService(session, _settings(), AvailableStorage()).get_or_create(
            seed.store_id, token, csrf
        )
    assert read.response.version == version
    async with owner_engine.connect() as connection:
        unchanged = (
            await connection.execute(
                sa.text("""
                    SELECT reservation_hold_until,
                           (SELECT count(*) FROM inventory_reservations
                            WHERE cart_id=:cart AND status='active')
                    FROM carts WHERE id=:cart
                    """),
                {"cart": cart_id},
            )
        ).one()
        assert tuple(unchanged) == (old_hold, 0)
    started = datetime.now(UTC)
    async with factory.begin() as session:
        refreshed = await CartService(session, _settings(), AvailableStorage()).refresh(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            idempotency_key="renew-expired-cycle-01",
        )
    async with owner_engine.connect() as connection:
        renewed = (
            await connection.execute(
                sa.text("""
                    SELECT reservation_hold_until, expires_at,
                           (SELECT coalesce(sum(quantity),0) FROM inventory_reservations
                            WHERE cart_id=:cart AND status='active'),
                           (SELECT reserved_quantity FROM inventory_levels WHERE id=:level)
                    FROM carts WHERE id=:cart
                    """),
                {"cart": cart_id, "level": seed.backorder_level_id},
            )
        ).one()
        assert renewed.reservation_hold_until > old_hold
        assert renewed.reservation_hold_until <= renewed.expires_at
        assert renewed.reservation_hold_until <= started + timedelta(minutes=121)
        assert renewed[2:] == (_UNIT, baseline + _UNIT)
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=refreshed.version,
            idempotency_key="renew-expired-cleanup",
        )

    token, csrf, version, cart_id = await _new_cart(cart_engine, seed.store_id)
    async with owner_engine.connect() as connection:
        initial_hold = await connection.scalar(
            sa.text("SELECT reservation_hold_until FROM carts WHERE id=:cart"),
            {"cart": cart_id},
        )
    async with factory.begin() as session:
        first = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.backorder_variant_id,
            quantity=Decimal("1"),
            idempotency_key="bounded-cycle-add-01",
        )
    async with factory.begin() as session:
        second = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=first.version,
            variant_id=seed.backorder_variant_id,
            quantity=Decimal("1"),
            idempotency_key="bounded-cycle-add-02",
        )
    async with owner_engine.connect() as connection:
        assert (
            await connection.scalar(
                sa.text("SELECT reservation_hold_until FROM carts WHERE id=:cart"),
                {"cart": cart_id},
            )
            == initial_hold
        )
    async with factory.begin() as session:
        await CartService(session, _settings(), AvailableStorage()).abandon(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=second.version,
            idempotency_key="bounded-cycle-cleanup",
        )


@pytest.mark.asyncio
async def test_cleanup_and_mutation_serialize_without_reservation_drift(
    cart_engine: AsyncEngine, owner_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, cart_id, item_id, baseline, _hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=_UNIT,
        active_quantity=_UNIT,
        hold_elapsed=True,
    )
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)

    async def cleanup() -> None:
        async with factory.begin() as session:
            await CartService(session, _settings(), AvailableStorage()).cleanup_expired(
                store_id=seed.store_id, limit=100
            )

    async def remove() -> bool:
        try:
            async with factory.begin() as session:
                await CartService(session, _settings(), AvailableStorage()).remove_item(
                    store_id=seed.store_id,
                    cart_token=token,
                    csrf_token=csrf,
                    version=version,
                    item_id=item_id,
                    idempotency_key="concurrent-expiry-remove",
                )
            return True
        except CartConflictError:
            return False

    _cleanup_result, removed = await asyncio.wait_for(
        asyncio.gather(cleanup(), remove()), timeout=10
    )
    if not removed:
        async with owner_engine.connect() as connection:
            current_version = await connection.scalar(
                sa.text("SELECT version FROM carts WHERE id=:cart"), {"cart": cart_id}
            )
        assert current_version is not None
        async with factory.begin() as session:
            await CartService(session, _settings(), AvailableStorage()).remove_item(
                store_id=seed.store_id,
                cart_token=token,
                csrf_token=csrf,
                version=current_version,
                item_id=item_id,
                idempotency_key="concurrent-expiry-retry",
            )
    async with owner_engine.connect() as connection:
        row = (
            await connection.execute(
                sa.text("""
                    SELECT item.status,
                           (SELECT count(*) FROM inventory_reservations
                            WHERE cart_id=:cart AND status='active'),
                           (SELECT reserved_quantity FROM inventory_levels WHERE id=:level)
                    FROM cart_items item WHERE item.id=:item
                    """),
                {
                    "cart": cart_id,
                    "item": item_id,
                    "level": seed.backorder_level_id,
                },
            )
        ).one()
        assert tuple(row) == ("removed", 0, baseline)


@pytest.mark.asyncio
async def test_database_rejects_invalid_hold_cycle_movement(
    owner_engine: AsyncEngine, seed: Seed
) -> None:
    _token, _csrf, _version, cart_id, _item_id, _baseline, hold = await _seed_reservation_state(
        owner_engine,
        seed,
        item_quantity=_UNIT,
    )
    async with owner_engine.connect() as connection:
        for boundary in (
            hold - timedelta(minutes=1),
            hold + timedelta(minutes=1),
            datetime.now(UTC) + timedelta(days=2),
        ):
            with pytest.raises((DBAPIError, IntegrityError)):
                await connection.execute(
                    sa.text("UPDATE carts SET reservation_hold_until=:boundary WHERE id=:cart"),
                    {"boundary": boundary, "cart": cart_id},
                )
            await connection.rollback()


@pytest.mark.asyncio
async def test_lifecycle_guards_and_store_aware_foreign_keys(
    owner_engine: AsyncEngine, cart_engine: AsyncEngine, seed: Seed
) -> None:
    token, csrf, version, cart_id = await _new_cart(cart_engine, seed.store_id)
    factory = async_sessionmaker(cart_engine, expire_on_commit=False)
    async with factory.begin() as session:
        response = await CartService(session, _settings(), AvailableStorage()).add_item(
            store_id=seed.store_id,
            cart_token=token,
            csrf_token=csrf,
            version=version,
            variant_id=seed.variant_id,
            quantity=Decimal("1"),
            idempotency_key="cart-guard-seed-001",
        )
    item_id = response.lines[0].id
    async with owner_engine.connect() as connection:
        for statement, parameters in (
            ("DELETE FROM carts WHERE id=:id", {"id": cart_id}),
            ("DELETE FROM cart_items WHERE id=:id", {"id": item_id}),
            (
                "UPDATE cart_items SET currency_code='EUR' WHERE id=:id",
                {"id": item_id},
            ),
            (
                "UPDATE carts SET version=version-1 WHERE id=:id",
                {"id": cart_id},
            ),
            (
                "UPDATE cart_events SET event_type='cleared' WHERE cart_id=:id",
                {"id": cart_id},
            ),
        ):
            with pytest.raises((DBAPIError, IntegrityError)):
                await connection.execute(sa.text(statement), parameters)
            await connection.rollback()
        foreign_product = await connection.scalar(
            sa.text("SELECT product_id FROM product_variants WHERE id=:id"),
            {"id": seed.foreign_variant_id},
        )
        with pytest.raises((DBAPIError, IntegrityError)):
            await connection.execute(
                sa.text("""
                    INSERT INTO cart_items (
                        store_id, cart_id, product_id, variant_id, quantity,
                        unit_price_minor, currency_code
                    ) VALUES (:store, :cart, :product, :variant, :quantity, 1, 'USD')
                    """),
                {
                    "store": seed.store_id,
                    "cart": cart_id,
                    "product": foreign_product,
                    "variant": seed.foreign_variant_id,
                    "quantity": _UNIT,
                },
            )


@pytest.mark.asyncio
async def test_http_cookie_csrf_domain_isolation_and_safe_projection(seed: Seed) -> None:
    app = create_application()
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://cart.example.com",
    ) as client:
        created = await client.get("/api/v1/storefront/cart")
        assert created.status_code == 200
        payload = created.json()
        assert set(payload) == {
            "status",
            "version",
            "currency_code",
            "coupon_code",
            "lines",
            "subtotal_minor",
            "discount_minor",
            "total_minor",
            "promotions",
            "expires_at",
        }
        assert "store_id" not in created.text and "token" not in created.text
        cart_cookie = client.cookies.get("commerce_cart")
        csrf_cookie = client.cookies.get("commerce_cart_csrf")
        assert cart_cookie and csrf_cookie
        denied = await client.post(
            "/api/v1/storefront/cart/clear",
            json={"version": payload["version"]},
            headers={"Idempotency-Key": "cart-http-denied-01"},
        )
        assert denied.status_code == 403
        cross_store = await client.post(
            "https://foreign-cart.example.com/api/v1/storefront/cart/clear",
            json={"version": payload["version"]},
            headers={
                "Origin": "https://foreign-cart.example.com",
                "Sec-Fetch-Site": "same-origin",
                "X-Cart-CSRF-Token": csrf_cookie,
                "Idempotency-Key": "cart-http-foreign-01",
                "Cookie": (f"commerce_cart={cart_cookie}; commerce_cart_csrf={csrf_cookie}"),
            },
        )
        assert cross_store.status_code == 404
        assert cross_store.json() == {"detail": {"code": "cart_not_found"}}
        assert cart_cookie not in cross_store.text and csrf_cookie not in cross_store.text
