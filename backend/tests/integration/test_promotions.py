"""Phase 3H promotion service checks on a new disposable PostgreSQL 18 database."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import validate_database_url
from app.models.audit_log import AuditLog
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.product_variant_value import ProductVariantValue
from app.models.promotion import Promotion, PromotionScopeAssignment
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.user import User
from app.schemas.promotions import (
    CouponConfigurationRequest,
    PreviewLineRequest,
    PromotionCreateRequest,
    PromotionPreviewRequest,
    PromotionScopeInput,
    PromotionUpdateRequest,
    ScopeReplacementRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.promotions import (
    PromotionConflictError,
    PromotionNotFoundError,
    PromotionService,
    PromotionValidationError,
)

MIGRATION_URL = os.getenv("PHASE3H_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3H_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3H_AUTH_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3H_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL)),
    reason="requires a newly named disposable Phase 3H PostgreSQL 18 database",
)


def _config() -> Config:
    return Config(str(BACKEND / "alembic.ini"))


async def _preflight() -> None:
    if os.getenv("PHASE3H_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3H disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3h_test_"):
        raise RuntimeError("Use a newly named phase3h_test_ database")
    identities = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
    ):
        validate_database_url("Phase 3H test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3H database")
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
        raise RuntimeError("Phase 3H database identities differ")


@pytest.fixture(scope="module")
def migrated_database() -> Iterator[None]:
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        command.upgrade(_config(), "head")
        try:
            yield
        finally:
            command.downgrade(_config(), "base")


@pytest.fixture
async def session_factory(
    migrated_database: None,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(RUNTIME_URL)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def _seed(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[StoreAccessContext, StoreAccessContext, list[ProductVariant]]:
    async with factory.begin() as session:
        actor = User(email=f"promotion-{uuid4()}@example.com")
        store = Store(name="Promotion Store", slug=f"promotion-{uuid4().hex}")
        other = Store(name="Other Store", slug=f"other-{uuid4().hex}")
        session.add_all([actor, store, other])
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
        product = Product(
            store_id=store.id,
            name="Color shirt",
            slug=f"color-shirt-{uuid4().hex}",
        )
        session.add_all([price_list, product])
        await session.flush()
        product.status = "active"
        product.published_at = product.created_at
        option = ProductOption(
            store_id=store.id,
            product_id=product.id,
            code="color",
            display_name="Color",
        )
        session.add(option)
        await session.flush()
        values = [
            ProductOptionValue(
                store_id=store.id,
                product_id=product.id,
                option_id=option.id,
                code=color,
                display_name=color.title(),
            )
            for color in ("red", "blue", "green")
        ]
        session.add_all(values)
        await session.flush()
        variants = [
            ProductVariant(
                store_id=store.id,
                product_id=product.id,
                combination_key=f"{option.id}={value.id}",
                status="active",
            )
            for value in values
        ]
        session.add_all(variants)
        await session.flush()
        session.add_all(
            [
                ProductVariantValue(
                    store_id=store.id,
                    product_id=product.id,
                    variant_id=variant.id,
                    option_id=option.id,
                    value_id=value.id,
                )
                for variant, value in zip(variants, values, strict=True)
            ]
        )
        for variant, amount in zip(variants, (1200, 900, 500), strict=True):
            session.add(
                ProductVariantPrice(
                    store_id=store.id,
                    product_id=product.id,
                    product_variant_id=variant.id,
                    price_list_id=price_list.id,
                    amount_minor=amount,
                )
            )
    permissions = frozenset(Permission)
    return (
        StoreAccessContext(store.id, actor.id, None, permissions, "platform"),
        StoreAccessContext(other.id, actor.id, None, permissions, "platform"),
        variants,
    )


def _buy_get_create() -> PromotionCreateRequest:
    return PromotionCreateRequest(
        name="Buy two get one free",
        promotion_type="buy_x_get_y",
        currency_code="USD",
        buy_quantity=2,
        get_quantity=1,
        starts_at=datetime(2026, 1, 1, tzinfo=UTC),
        ends_at=datetime(2027, 1, 1, tzinfo=UTC),
        minimum_qualifying_quantity=3,
        eligibility_mode="scoped",
    )


async def test_authoritative_three_color_preview_and_cross_store_denial(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, other_context, variants = await _seed(session_factory)
    async with session_factory.begin() as session:
        service = PromotionService(session)
        promotion = await service.create(context, _buy_get_create())
        detail = await service.replace_scopes(
            context,
            promotion.id,
            ScopeReplacementRequest(
                expected_version=promotion.version,
                eligibility_mode="scoped",
                qualifying_scopes=[
                    PromotionScopeInput(scope_type="variant", target_id=variant.id)
                    for variant in variants
                ],
            ),
        )
        activated = await service.activate(context, promotion.id, detail.version)
        result = await service.preview(
            context,
            PromotionPreviewRequest(
                evaluated_at=datetime(2026, 9, 25, tzinfo=UTC),
                lines=[
                    PreviewLineRequest(variant_id=variant.id, quantity=1)
                    for variant in reversed(variants)
                ],
            ),
        )
        assert result.currency_code == "USD"
        assert result.subtotal_minor == 2600
        assert result.discount_minor == 500
        assert result.total_minor == 2100
        assert [line.discount_minor for line in result.lines].count(500) == 1
        assert result.applications[0].discounted_units == 1
        assert activated.status == "active"
        with pytest.raises(PromotionNotFoundError):
            await service.detail(other_context, promotion.id)


async def test_explicit_overlapping_scopes_do_not_reuse_reward_units(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _other_context, variants = await _seed(session_factory)
    product_id = variants[0].product_id
    async with session_factory.begin() as session:
        service = PromotionService(session)
        promotion = await service.create(
            context,
            _buy_get_create().model_copy(
                update={
                    "name": "Explicit overlapping buy two get one",
                    "minimum_qualifying_quantity": 2,
                }
            ),
        )
        detail = await service.replace_scopes(
            context,
            promotion.id,
            ScopeReplacementRequest(
                expected_version=promotion.version,
                eligibility_mode="scoped",
                reward_scope_mode="explicit",
                qualifying_scopes=[PromotionScopeInput(scope_type="product", target_id=product_id)],
                reward_scopes=[PromotionScopeInput(scope_type="product", target_id=product_id)],
            ),
        )
        await service.activate(context, promotion.id, detail.version)

        two_units = await service.preview(
            context,
            PromotionPreviewRequest(
                evaluated_at=datetime(2026, 9, 25, tzinfo=UTC),
                lines=[PreviewLineRequest(variant_id=variants[0].id, quantity=2)],
            ),
        )
        assert two_units.discount_minor == 0
        assert two_units.applications == []

        three_colors = await service.preview(
            context,
            PromotionPreviewRequest(
                evaluated_at=datetime(2026, 9, 25, tzinfo=UTC),
                lines=[
                    PreviewLineRequest(variant_id=variant.id, quantity=1)
                    for variant in reversed(variants)
                ],
            ),
        )
        assert three_colors.discount_minor == 500
        assert three_colors.total_minor == 2100
        assert three_colors.applications[0].discounted_units == 1


async def test_noops_versions_audits_stale_lifecycle_and_history(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _other_context, variants = await _seed(session_factory)
    async with session_factory.begin() as session:
        service = PromotionService(session)
        promotion = await service.create(context, _buy_get_create())
        initial_version = promotion.version
        same = await service.update(
            context,
            promotion.id,
            PromotionUpdateRequest(expected_version=initial_version, name=promotion.name),
        )
        assert same.version == initial_version
        with pytest.raises(PromotionConflictError) as stale:
            await service.update(
                context,
                promotion.id,
                PromotionUpdateRequest(expected_version=initial_version + 1, name="Stale"),
            )
        assert stale.value.code == "stale_version"
        detail = await service.replace_scopes(
            context,
            promotion.id,
            ScopeReplacementRequest(
                expected_version=initial_version,
                eligibility_mode="scoped",
                qualifying_scopes=[
                    PromotionScopeInput(scope_type="variant", target_id=variant.id)
                    for variant in variants
                ],
            ),
        )
        same_detail = await service.replace_scopes(
            context,
            promotion.id,
            ScopeReplacementRequest(
                expected_version=detail.version,
                eligibility_mode="scoped",
                qualifying_scopes=[
                    PromotionScopeInput(scope_type="variant", target_id=variant.id)
                    for variant in variants
                ],
            ),
        )
        assert same_detail.version == detail.version
        archived = await service.archive(context, promotion.id, detail.version)
        with pytest.raises(PromotionValidationError, match="cannot reactivate"):
            await service.activate(context, promotion.id, archived.version)
        actions = list(
            await session.scalars(
                sa.select(AuditLog.action)
                .where(AuditLog.subject_id == promotion.id)
                .order_by(AuditLog.occurred_at, AuditLog.id)
            )
        )
        assert actions == [
            "promotion.created",
            "promotion.scopes_replaced",
            "promotion.archived",
        ]
        history = list(
            await session.scalars(
                sa.select(PromotionScopeAssignment).where(
                    PromotionScopeAssignment.promotion_id == promotion.id
                )
            )
        )
        assert len(history) == 3
        assert all(scope.assigned_by_user_id == context.principal_user_id for scope in history)


async def test_coupon_conflict_rolls_back_version_and_audit(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _other_context, _variants = await _seed(session_factory)
    async with session_factory.begin() as session:
        service = PromotionService(session)
        first = await service.create(context, _buy_get_create())
        second_payload = _buy_get_create().model_copy(update={"name": "Second offer"})
        second = await service.create(context, second_payload)
        first = await service.configure_coupon(
            context,
            first.id,
            CouponConfigurationRequest(expected_version=first.version, coupon_code=" save_10 "),
        )
        assert first.coupon_code == "SAVE_10"
        second_id = second.id
        second_version = second.version
    with pytest.raises(PromotionConflictError) as conflict:
        async with session_factory.begin() as session:
            await PromotionService(session).configure_coupon(
                context,
                second_id,
                CouponConfigurationRequest(expected_version=second_version, coupon_code="SAVE_10"),
            )
    assert conflict.value.code == "coupon_code_conflict"
    async with session_factory() as session:
        persisted = await session.scalar(
            sa.select(Promotion).where(
                Promotion.store_id == context.store_id, Promotion.id == second_id
            )
        )
        assert persisted is not None
        assert persisted.version == second_version
        assert persisted.coupon_code is None
        assert not await session.scalar(
            sa.select(AuditLog.id).where(
                AuditLog.subject_id == second_id,
                AuditLog.action == "promotion.coupon_configured",
            )
        )


async def test_currency_mismatch_fails_without_audit(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    context, _other_context, _variants = await _seed(session_factory)
    async with session_factory.begin() as session:
        with pytest.raises(PromotionValidationError, match="store currency"):
            await PromotionService(session).create(
                context,
                _buy_get_create().model_copy(update={"currency_code": "EUR"}),
            )
    async with session_factory() as session:
        assert not await session.scalar(
            sa.select(AuditLog.id).where(
                AuditLog.store_id == context.store_id,
                AuditLog.action == "promotion.created",
            )
        )
