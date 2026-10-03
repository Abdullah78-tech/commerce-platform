"""Phase 3G inventory checks on a new disposable PostgreSQL 18 database."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import models  # noqa: F401 -- register ORM metadata
from app.core.config import validate_database_url
from app.database.base import Base
from app.models.audit_log import AuditLog
from app.models.inventory import (
    InventoryLevel,
    InventoryLocation,
    InventoryMovement,
    InventoryOperation,
)
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.store import Store
from app.models.user import User
from app.schemas.inventory import (
    AdjustmentRequest,
    LevelCreateRequest,
    LevelUpdateRequest,
    LocationCreateRequest,
    LocationUpdateRequest,
    TransferRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, StoreRole
from app.services.inventory import (
    InventoryConflictError,
    InventoryNotFoundError,
    InventoryService,
    InventoryValidationError,
)

MIGRATION_URL = os.getenv("PHASE3G_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3G_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3G_AUTH_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3G_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL)),
    reason="requires a newly named disposable Phase 3G PostgreSQL 18 database",
)


async def _preflight() -> None:
    if os.getenv("PHASE3G_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3G disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3g_test_"):
        raise RuntimeError("Use a newly named phase3g_test_ database")
    identities = []
    for url, role in (
        (MIGRATION_URL, "commerce_migration"),
        (RUNTIME_URL, "commerce_runtime"),
        (AUTH_URL, "commerce_auth"),
    ):
        validate_database_url("Phase 3G test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3G database")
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
                  AND c.relname NOT LIKE 'inventory_%'
                  AND c.relname NOT IN (
                      'promotions', 'promotion_scope_assignments',
                      'storefront_configuration_revisions',
                      'storefront_configurations',
                      'storefront_revision_references',
                      'carts', 'cart_items', 'cart_events',
                      'cart_idempotency_records'
                  )
                ORDER BY c.relname
            """)
            )
            return [tuple(row) for row in rows]
    finally:
        await engine.dispose()


async def _inventory_tables_absent() -> bool:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            return not bool(
                await connection.scalar(
                    sa.text("""
                SELECT EXISTS (SELECT 1 FROM pg_tables
                WHERE schemaname='public' AND tablename LIKE 'inventory_%')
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
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        config = Config(str(BACKEND / "alembic.ini"))
        command.upgrade(config, "head")
        legacy = asyncio.run(_legacy_state())
        command.downgrade(config, "0012")
        assert asyncio.run(_inventory_tables_absent())
        assert asyncio.run(_legacy_state()) == legacy
        command.upgrade(config, "head")
        assert asyncio.run(_legacy_state()) == legacy
        try:
            yield
        finally:
            command.downgrade(config, "base")
            asyncio.run(_remove_marker())


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as database_session:
        try:
            yield database_session
            await database_session.commit()
        except BaseException:
            await database_session.rollback()
            raise
    await engine.dispose()


async def _store_actor(session: AsyncSession) -> tuple[Store, StoreAccessContext]:
    suffix = uuid4().hex[:12]
    store = Store(name="Inventory Store", slug=f"inventory-{suffix}")
    actor = User(email=f"inventory-{suffix}@example.com")
    session.add_all((store, actor))
    await session.flush()
    context = StoreAccessContext(
        store_id=store.id,
        principal_user_id=actor.id,
        role=StoreRole.STORE_OWNER,
        permissions=frozenset(ROLE_PERMISSIONS[StoreRole.STORE_OWNER]),
        authorization_scope="store",
    )
    return store, context


async def _variant(
    session: AsyncSession, store_id: UUID, *, scale: int = 0
) -> tuple[Product, ProductVariant]:
    suffix = uuid4().hex[:12]
    product = Product(
        store_id=store_id, name="Inventory Product", slug=f"inventory-product-{suffix}"
    )
    session.add(product)
    await session.flush()
    variant = ProductVariant(
        store_id=store_id,
        product_id=product.id,
        combination_key="",
        sku=f"INV-{suffix.upper()}",
        quantity_scale=scale,
        quantity_step=Decimal("0.25" if scale else "1"),
        selling_unit_code="meter" if scale else "item",
    )
    session.add(variant)
    await session.flush()
    return product, variant


async def _count(session: AsyncSession, model: type) -> int:
    return await session.scalar(sa.select(sa.func.count()).select_from(model)) or 0


async def _level_movement_count(session: AsyncSession, level_id: UUID) -> int:
    return (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(InventoryMovement)
            .where(InventoryMovement.inventory_level_id == level_id)
        )
        or 0
    )


async def _insert_movement(
    session: AsyncSession,
    *,
    context: StoreAccessContext,
    level: InventoryLevel,
    reason: str,
    delta: int,
    balance: int,
    version: int,
    movement_type: str = "adjustment",
) -> None:
    await session.execute(
        sa.text("""
            INSERT INTO inventory_movements
            (store_id, location_id, product_id, variant_id, inventory_level_id,
             movement_type, quantity_delta, resulting_on_hand_quantity,
             resulting_level_version, reason_code, actor_user_id)
            VALUES (:store, :location, :product, :variant, :level,
                    :movement_type, :delta, :balance, :version, :reason, :actor)
        """),
        {
            "store": context.store_id,
            "location": level.location_id,
            "product": level.product_id,
            "variant": level.variant_id,
            "level": level.id,
            "movement_type": movement_type,
            "delta": delta,
            "balance": balance,
            "version": version,
            "reason": reason,
            "actor": context.principal_user_id,
        },
    )


async def test_schema_metadata_grants_and_ownership() -> None:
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
            for table in (
                "inventory_locations",
                "inventory_levels",
                "inventory_movements",
                "inventory_operations",
            ):
                owner = await connection.scalar(
                    sa.text(
                        "SELECT tableowner FROM pg_tables "
                        "WHERE schemaname='public' AND tablename=:table"
                    ),
                    {"table": table},
                )
                assert owner == "commerce_migration"
                for role in ("commerce_auth",):
                    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                        assert not await connection.scalar(
                            sa.text("SELECT has_table_privilege(:role, :table, :privilege)"),
                            {"role": role, "table": table, "privilege": privilege},
                        )
                public_privileges = await connection.scalar(
                    sa.text("""
                        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace,
                        LATERAL aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) acl
                        WHERE n.nspname='public' AND c.relname=:table AND acl.grantee=0
                    """),
                    {"table": table},
                )
                assert public_privileges == 0
                for privilege in ("SELECT", "INSERT"):
                    assert await connection.scalar(
                        sa.text(
                            "SELECT has_table_privilege('commerce_runtime', :table, :privilege)"
                        ),
                        {"table": table, "privilege": privilege},
                    )
                for privilege in ("DELETE", "TRUNCATE"):
                    assert not await connection.scalar(
                        sa.text(
                            "SELECT has_table_privilege('commerce_runtime', :table, :privilege)"
                        ),
                        {"table": table, "privilege": privilege},
                    )
            for table, allowed, denied in (
                ("inventory_locations", "name", "code"),
                ("inventory_levels", "on_hand_quantity", "reserved_quantity"),
                ("inventory_movements", None, "quantity_delta"),
                ("inventory_operations", None, "result"),
            ):
                if allowed:
                    assert await connection.scalar(
                        sa.text(
                            "SELECT has_column_privilege("
                            "'commerce_runtime', :table, :column, 'UPDATE')"
                        ),
                        {"table": table, "column": allowed},
                    )
                assert not await connection.scalar(
                    sa.text(
                        "SELECT has_column_privilege('commerce_runtime', :table, :column, 'UPDATE')"
                    ),
                    {"table": table, "column": denied},
                )
            assert not await connection.scalar(
                sa.text(
                    "SELECT has_column_privilege('commerce_runtime', 'inventory_levels', "
                    "'stock_change_transaction_id', 'UPDATE')"
                )
            )
            for function in (
                "inventory_location_lifecycle_guard()",
                "inventory_level_insert_guard()",
                "inventory_level_active_location_guard()",
                "inventory_level_movement_guard()",
                "inventory_movement_level_guard()",
            ):
                assert not await connection.scalar(
                    sa.text(
                        "SELECT has_function_privilege('commerce_runtime', :function, 'EXECUTE')"
                    ),
                    {"function": function},
                )
                assert not await connection.scalar(
                    sa.text("SELECT has_function_privilege('commerce_auth', :function, 'EXECUTE')"),
                    {"function": function},
                )
                assert (
                    await connection.scalar(
                        sa.text(
                            "SELECT pg_get_userbyid(proowner) FROM pg_proc "
                            "WHERE oid=CAST(:name AS regprocedure)"
                        ),
                        {"name": function},
                    )
                    == "commerce_migration"
                )
                assert await connection.scalar(
                    sa.text(
                        "SELECT proconfig @> ARRAY['search_path=pg_catalog, public'] "
                        "FROM pg_proc WHERE oid=CAST(:name AS regprocedure)"
                    ),
                    {"name": function},
                )
                assert not await connection.scalar(
                    sa.text("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_proc p,
                            LATERAL aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) acl
                            WHERE p.oid=CAST(:name AS regprocedure) AND acl.grantee=0
                        )
                    """),
                    {"name": function},
                )
            triggers = (
                await connection.execute(
                    sa.text("""
                    SELECT tgname, tgdeferrable, tginitdeferred
                    FROM pg_trigger WHERE tgname IN
                    ('tr_inventory_level_movement_required',
                     'tr_inventory_movement_level_change_required')
                    ORDER BY tgname
                """)
                )
            ).all()
            assert triggers == [
                ("tr_inventory_level_movement_required", True, True),
                ("tr_inventory_movement_level_change_required", True, True),
            ]
            opening_index = (
                await connection.execute(
                    sa.text("""
                    SELECT i.indisunique, pg_get_expr(i.indpred, i.indrelid),
                           pg_get_userbyid(c.relowner)
                    FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
                    WHERE c.relname='uq_inventory_movements_opening_once'
                """)
                )
            ).one_or_none()
            assert opening_index is not None
            assert opening_index[0] is True
            assert "reason_code" in opening_index[1]
            assert "opening_stock" in opening_index[1]
            assert opening_index[2] == "commerce_migration"
            assert (
                await connection.scalar(
                    sa.text("""
                SELECT count(*) FROM pg_constraint WHERE conname =
                'ck_inventory_movements_reason_delta_sign'
            """)
                )
                == 1
            )
            for privilege in ("CREATE",):
                assert not await connection.scalar(
                    sa.text("SELECT has_schema_privilege('commerce_runtime','public',:privilege)"),
                    {"privilege": privilege},
                )
    finally:
        await engine.dispose()


async def test_inventory_flow(session: AsyncSession) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    service = InventoryService(session)
    first = await service.create_location(context, LocationCreateRequest(code="MAIN", name="Main"))
    second = await service.create_location(context, LocationCreateRequest(code="SIDE", name="Side"))
    location_audit = await _count(session, AuditLog)
    unchanged_location = await service.update_location(
        context, first.id, LocationUpdateRequest(expected_version=first.version, name="Main")
    )
    assert unchanged_location.version == first.version
    assert await _count(session, AuditLog) == location_audit
    level = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=first.id,
            product_id=product.id,
            variant_id=variant.id,
            safety_stock_quantity=1_000_000,
            low_stock_threshold=2_000_000,
        ),
    )
    other = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=second.id,
            product_id=product.id,
            variant_id=variant.id,
        ),
    )
    assert level.availability_state == "out_of_stock"
    audit_before = await _count(session, AuditLog)
    same = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=first.id,
            product_id=product.id,
            variant_id=variant.id,
            safety_stock_quantity=1_000_000,
            low_stock_threshold=2_000_000,
        ),
    )
    assert same.version == level.version
    assert await _count(session, AuditLog) == audit_before
    opening = AdjustmentRequest(
        expected_version=level.version,
        quantity_delta=2_000_000,
        reason_code="opening_stock",
        idempotency_key="opening-stock-123456",
    )
    result = await service.adjust(context, level.id, opening)
    assert result.level.availability_state == "low_stock"
    assert result.level.available_quantity == 1_000_000
    assert result.movement_id is not None
    with pytest.raises(IntegrityError) as direct_archive:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "UPDATE inventory_locations SET status='archived', "
                    "archived_at=CURRENT_TIMESTAMP, version=version+1 WHERE id=:location"
                ),
                {"location": first.id},
            )
    assert "Inventory location contains stock" in str(direct_archive.value)
    audit_after = await _count(session, AuditLog)
    movement_after = await _count(session, InventoryMovement)
    retry = await service.adjust(context, level.id, opening)
    assert retry == result
    assert await _count(session, AuditLog) == audit_after
    assert await _count(session, InventoryMovement) == movement_after
    with pytest.raises(InventoryConflictError) as reused:
        await service.adjust(
            context, level.id, opening.model_copy(update={"quantity_delta": 3_000_000})
        )
    assert reused.value.code == "idempotency_conflict"
    with pytest.raises(InventoryConflictError) as stale:
        await service.adjust(
            context,
            level.id,
            AdjustmentRequest(
                expected_version=level.version,
                quantity_delta=1_000_000,
                reason_code="manual_increase",
                idempotency_key="new-stale-key-1234",
            ),
        )
    assert stale.value.code == "stale_version"
    with pytest.raises(InventoryValidationError, match="Insufficient"):
        await service.adjust(
            context,
            level.id,
            AdjustmentRequest(
                expected_version=result.level.version,
                quantity_delta=-3_000_000,
                reason_code="manual_decrease",
                idempotency_key="decrease-key-12345",
            ),
        )
    no_op = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=result.level.version,
            quantity_delta=0,
            reason_code="stock_count_correction",
            idempotency_key="no-op-key-12345678",
        ),
    )
    assert no_op.level.version == result.level.version and no_op.movement_id is None
    assert await _count(session, InventoryMovement) == movement_after
    assert await _count(session, AuditLog) == audit_after
    await session.commit()
    with pytest.raises(InventoryValidationError, match="zero"):
        await service.archive_location(context, first.id, first.version)
    transfer = TransferRequest(
        source_level_id=level.id,
        destination_level_id=other.id,
        expected_source_version=result.level.version,
        expected_destination_version=other.version,
        quantity=1_000_000,
        idempotency_key="transfer-key-123456",
    )
    transferred = await service.transfer(context, transfer)
    await session.commit()
    assert transferred.source.on_hand_quantity == 1_000_000
    assert transferred.destination.on_hand_quantity == 1_000_000
    assert await service.transfer(context, transfer) == transferred
    assert await _count(session, InventoryMovement) == movement_after + 2
    assert (
        await service.variant_availability(context, product.id, variant.id)
    ).availability_state == "low_stock"
    with pytest.raises(InventoryConflictError):
        await service.update_level(
            context,
            level.id,
            LevelUpdateRequest(expected_version=result.level.version, allow_backorder=True),
        )
    changed = await service.update_level(
        context,
        level.id,
        LevelUpdateRequest(expected_version=transferred.source.version, allow_backorder=True),
    )
    assert changed.allow_backorder
    unchanged = await service.update_level(
        context,
        level.id,
        LevelUpdateRequest(expected_version=changed.version, allow_backorder=True),
    )
    assert unchanged.version == changed.version
    assert (
        len(
            await service.list_levels(
                context,
                cursor=None,
                limit=10,
                product_id=product.id,
                variant_id=variant.id,
                location_id=None,
                availability_state=None,
                low_stock=None,
            )
        )
        == 2
    )
    assert (
        len(
            await service.movements(
                context,
                cursor=None,
                limit=10,
                level_id=level.id,
                product_id=None,
                variant_id=None,
                location_id=None,
            )
        )
        == 2
    )


async def test_store_scope_wrong_product_constraints_and_immutable_ledger(
    session: AsyncSession,
) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    other_product, _ = await _variant(session, store.id)
    foreign_store, foreign_context = await _store_actor(session)
    service = InventoryService(session)
    location = await service.create_location(
        context, LocationCreateRequest(code="MAIN", name="Main")
    )
    other_location = await service.create_location(
        context, LocationCreateRequest(code="OTHER", name="Other")
    )
    foreign_location = await service.create_location(
        foreign_context, LocationCreateRequest(code="MAIN", name="Foreign")
    )
    with pytest.raises(InventoryNotFoundError):
        await service.location(foreign_context, location.id)
    with pytest.raises(InventoryNotFoundError):
        await service.initialize_level(
            foreign_context,
            LevelCreateRequest(
                location_id=location.id, product_id=product.id, variant_id=variant.id
            ),
        )
    with pytest.raises(InventoryNotFoundError):
        await service.initialize_level(
            context,
            LevelCreateRequest(
                location_id=foreign_location.id, product_id=product.id, variant_id=variant.id
            ),
        )
    with pytest.raises(InventoryNotFoundError):
        await service.initialize_level(
            context,
            LevelCreateRequest(
                location_id=location.id, product_id=other_product.id, variant_id=variant.id
            ),
        )
    level = await service.initialize_level(
        context,
        LevelCreateRequest(location_id=location.id, product_id=product.id, variant_id=variant.id),
    )

    async def rejected(statement: str, params: dict[str, object], expected: str) -> None:
        with pytest.raises((IntegrityError, ProgrammingError)) as error:
            async with session.begin_nested():
                await session.execute(sa.text(statement), params)
                await session.flush()
        assert expected in str(error.value)

    await rejected(
        "INSERT INTO inventory_levels (store_id,location_id,product_id,variant_id) "
        "VALUES (:store,:location,:product,:variant)",
        {
            "store": store.id,
            "location": other_location.id,
            "product": other_product.id,
            "variant": variant.id,
        },
        "fk_inventory_levels_store_product_variant",
    )
    await rejected(
        "INSERT INTO inventory_levels (store_id,location_id,product_id,variant_id) "
        "VALUES (:store,:location,:product,:variant)",
        {
            "store": store.id,
            "location": foreign_location.id,
            "product": product.id,
            "variant": variant.id,
        },
        "fk_inventory_levels_store_location",
    )
    await rejected(
        "INSERT INTO inventory_levels "
        "(store_id,location_id,product_id,variant_id,reserved_quantity) "
        "VALUES (:store,:location,:product,:variant,1)",
        {
            "store": store.id,
            "location": other_location.id,
            "product": product.id,
            "variant": variant.id,
        },
        "ck_inventory_levels_reserved_bounded",
    )
    await rejected(
        "INSERT INTO inventory_levels "
        "(store_id,location_id,product_id,variant_id,on_hand_quantity) "
        "VALUES (:store,:location,:product,:variant,1000000)",
        {
            "store": store.id,
            "location": other_location.id,
            "product": product.id,
            "variant": variant.id,
        },
        "Inventory level must start at zero stock",
    )
    await rejected(
        "INSERT INTO inventory_movements "
        "(store_id,location_id,product_id,variant_id,inventory_level_id,"
        "movement_type,quantity_delta,resulting_on_hand_quantity,"
        "resulting_level_version,reason_code,actor_user_id) "
        "VALUES (:store,:location,:product,:variant,:level,'transfer_in',1,1,2,"
        "'manual_increase',:actor)",
        {
            "store": store.id,
            "location": location.id,
            "product": product.id,
            "variant": variant.id,
            "level": level.id,
            "actor": context.principal_user_id,
        },
        "ck_inventory_movements_reason_matches_type",
    )
    with pytest.raises(IntegrityError) as unlogged:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "UPDATE inventory_levels SET on_hand_quantity=1000000, version=version+1 "
                    "WHERE id=:level"
                ),
                {"level": level.id},
            )
            await session.execute(
                sa.text("SET CONSTRAINTS tr_inventory_level_movement_required IMMEDIATE")
            )
    assert "Inventory movement is required" in str(unlogged.value)
    await rejected(
        "UPDATE inventory_levels SET reserved_quantity=1 WHERE id=:id",
        {"id": level.id},
        "permission denied",
    )
    await rejected(
        "UPDATE inventory_levels SET stock_change_transaction_id=1 WHERE id=:id",
        {"id": level.id},
        "permission denied",
    )
    await rejected(
        "UPDATE inventory_locations SET code='OTHER' WHERE id=:id",
        {"id": location.id},
        "permission denied",
    )
    await rejected(
        "UPDATE inventory_movements SET quantity_delta=1 WHERE store_id=:store",
        {"store": store.id},
        "permission denied",
    )
    await rejected(
        "DELETE FROM inventory_movements WHERE store_id=:store",
        {"store": store.id},
        "permission denied",
    )


async def test_movement_commit_requires_matching_level_change(session: AsyncSession) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    service = InventoryService(session)
    location = await service.create_location(
        context, LocationCreateRequest(code="LEDGER", name="Ledger")
    )
    created = await service.initialize_level(
        context,
        LevelCreateRequest(location_id=location.id, product_id=product.id, variant_id=variant.id),
    )
    level = await service.repo.level(store.id, created.id)
    assert level is not None
    await session.commit()

    with pytest.raises(IntegrityError) as future:
        await _insert_movement(
            session,
            context=context,
            level=level,
            reason="manual_increase",
            delta=1_000_000,
            balance=1_000_000,
            version=2,
        )
        await session.commit()
    assert "Inventory movement must match a stock change" in str(future.value)
    await session.rollback()
    await session.refresh(level)
    assert await _level_movement_count(session, level.id) == 0

    with pytest.raises(IntegrityError) as unlogged:
        await session.execute(
            sa.text("""
                UPDATE inventory_levels SET on_hand_quantity=1000000,
                version=version+1 WHERE id=:level
            """),
            {"level": level.id},
        )
        await session.commit()
    assert "Inventory movement is required" in str(unlogged.value)
    await session.rollback()
    await session.refresh(level)

    for balance, version, delta in (
        (2_000_000, 2, 1_000_000),
        (1_000_000, 3, 1_000_000),
        (1_000_000, 2, 2_000_000),
    ):
        with pytest.raises(IntegrityError) as mismatch:
            async with session.begin_nested():
                await session.execute(
                    sa.text("""
                        UPDATE inventory_levels SET on_hand_quantity=1000000,
                        version=version+1 WHERE id=:level
                    """),
                    {"level": level.id},
                )
                await _insert_movement(
                    session,
                    context=context,
                    level=level,
                    reason="manual_increase",
                    delta=delta,
                    balance=balance,
                    version=version,
                )
                await session.execute(
                    sa.text("SET CONSTRAINTS tr_inventory_movement_level_change_required IMMEDIATE")
                )
        assert "Inventory movement must match a stock change" in str(mismatch.value)
    assert await _level_movement_count(session, level.id) == 0
    assert (await service.level(context, level.id)).on_hand_quantity == 0


async def test_opening_stock_is_historical_and_reasons_have_database_signs(
    session: AsyncSession,
) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    service = InventoryService(session)
    location = await service.create_location(
        context, LocationCreateRequest(code="OPENING", name="Opening")
    )
    created = await service.initialize_level(
        context,
        LevelCreateRequest(location_id=location.id, product_id=product.id, variant_id=variant.id),
    )
    level = await service.repo.level(store.id, created.id)
    assert level is not None
    for reason, delta, movement_type in (
        ("opening_stock", -1, "adjustment"),
        ("manual_increase", -1, "adjustment"),
        ("returned", -1, "adjustment"),
        ("manual_decrease", 1, "adjustment"),
        ("damaged", 1, "adjustment"),
        ("transfer_in", -1, "transfer_in"),
        ("transfer_out", 1, "transfer_out"),
    ):
        with pytest.raises(IntegrityError) as invalid_sign:
            async with session.begin_nested():
                await _insert_movement(
                    session,
                    context=context,
                    level=level,
                    reason=reason,
                    delta=delta,
                    balance=delta,
                    version=2,
                    movement_type=movement_type,
                )
        assert "ck_inventory_movements_reason_delta_sign" in str(invalid_sign.value)

    opened = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=created.version,
            quantity_delta=1_000_000,
            reason_code="opening_stock",
            idempotency_key="historical-open-1234",
        ),
    )
    await session.commit()
    depleted = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=opened.level.version,
            quantity_delta=-1_000_000,
            reason_code="manual_decrease",
            idempotency_key="historical-empty-123",
        ),
    )
    await session.commit()
    before = (
        await _count(session, InventoryMovement),
        await _count(session, InventoryOperation),
        await _count(session, AuditLog),
    )
    with pytest.raises(InventoryValidationError, match="already been recorded"):
        await service.adjust(
            context,
            level.id,
            AdjustmentRequest(
                expected_version=depleted.level.version,
                quantity_delta=1_000_000,
                reason_code="opening_stock",
                idempotency_key="historical-again-123",
            ),
        )
    assert (await service.level(context, level.id)).version == depleted.level.version
    assert (await service.level(context, level.id)).on_hand_quantity == 0
    assert (
        await _count(session, InventoryMovement),
        await _count(session, InventoryOperation),
        await _count(session, AuditLog),
    ) == before
    with pytest.raises(IntegrityError) as duplicate:
        async with session.begin_nested():
            await _insert_movement(
                session,
                context=context,
                level=level,
                reason="opening_stock",
                delta=1_000_000,
                balance=1_000_000,
                version=depleted.level.version + 1,
            )
    assert "uq_inventory_movements_opening_once" in str(duplicate.value)
    with pytest.raises(IntegrityError) as historical_delta:
        async with session.begin_nested():
            await session.execute(
                sa.text("""
                    UPDATE inventory_levels SET on_hand_quantity=1000000,
                    version=version+1 WHERE id=:level
                """),
                {"level": level.id},
            )
            await _insert_movement(
                session,
                context=context,
                level=level,
                reason="manual_increase",
                delta=2_000_000,
                balance=1_000_000,
                version=depleted.level.version + 1,
            )
            await session.execute(
                sa.text("SET CONSTRAINTS tr_inventory_movement_level_change_required IMMEDIATE")
            )
    assert "Inventory movement must match a stock change" in str(historical_delta.value)
    assert (await service.level(context, level.id)).on_hand_quantity == 0
    assert (
        await _count(session, InventoryMovement),
        await _count(session, InventoryOperation),
        await _count(session, AuditLog),
    ) == before


async def test_archive_exclusion_and_failed_transaction_rollback(session: AsyncSession) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    service = InventoryService(session)
    location = await service.create_location(
        context, LocationCreateRequest(code="CLOSE", name="Close")
    )
    level = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=location.id,
            product_id=product.id,
            variant_id=variant.id,
            allow_backorder=True,
        ),
    )
    before = (await _count(session, InventoryMovement), await _count(session, AuditLog))
    operations_before = await _count(session, InventoryOperation)
    with pytest.raises(RuntimeError, match="rollback"):
        async with session.begin_nested():
            await service.adjust(
                context,
                level.id,
                AdjustmentRequest(
                    expected_version=level.version,
                    quantity_delta=1_000_000,
                    reason_code="opening_stock",
                    idempotency_key="rollback-key-12345",
                ),
            )
            await session.flush()
            raise RuntimeError("rollback")
    stored_level = await service.repo.level(context.store_id, level.id)
    assert stored_level is not None
    await session.refresh(stored_level)
    assert (await service.level(context, level.id)).on_hand_quantity == 0
    assert (await _count(session, InventoryMovement), await _count(session, AuditLog)) == before
    assert await _count(session, InventoryOperation) == operations_before
    archived = await service.archive_location(context, location.id, location.version)
    assert archived.status == "archived"
    with pytest.raises(IntegrityError) as direct_reopen:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "UPDATE inventory_locations SET status='active', archived_at=NULL, "
                    "version=version+1 WHERE id=:location"
                ),
                {"location": location.id},
            )
    assert "archival are immutable" in str(direct_reopen.value)
    with pytest.raises(IntegrityError) as direct_stock:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "UPDATE inventory_levels SET on_hand_quantity=1000000, version=version+1 "
                    "WHERE id=:level"
                ),
                {"level": level.id},
            )
    assert "Archived inventory location cannot change stock" in str(direct_stock.value)
    assert (
        await service.variant_availability(context, product.id, variant.id)
    ).availability_state == "out_of_stock"
    with pytest.raises(InventoryValidationError):
        await service.adjust(
            context,
            level.id,
            AdjustmentRequest(
                expected_version=level.version,
                quantity_delta=1_000_000,
                reason_code="opening_stock",
                idempotency_key="archived-key-12345",
            ),
        )
    with pytest.raises(InventoryValidationError):
        await service.update_location(
            context,
            location.id,
            LocationUpdateRequest(expected_version=archived.version, name="Reopen"),
        )


async def test_scaled_backorder_code_reservation_and_permissions(session: AsyncSession) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id, scale=2)
    service = InventoryService(session)
    location = await service.create_location(
        context, LocationCreateRequest(code="METER", name="Meter stockroom")
    )
    read_context = StoreAccessContext(
        store_id=store.id,
        principal_user_id=context.principal_user_id,
        role=StoreRole.PRODUCT_MANAGER,
        permissions=frozenset(ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]),
        authorization_scope="store",
    )
    assert (await service.location(read_context, location.id)).id == location.id
    with pytest.raises(PermissionError):
        await service.create_location(
            read_context, LocationCreateRequest(code="DENIED", name="Denied")
        )
    level = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=location.id,
            product_id=product.id,
            variant_id=variant.id,
            safety_stock_quantity=250_000,
            low_stock_threshold=500_000,
            allow_backorder=True,
        ),
    )
    with pytest.raises(InventoryValidationError, match="scale and step"):
        await service.adjust(
            context,
            level.id,
            AdjustmentRequest(
                expected_version=level.version,
                quantity_delta=100_000,
                reason_code="manual_increase",
                idempotency_key="invalid-scale-1234",
            ),
        )
    opened = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=level.version,
            quantity_delta=250_000,
            reason_code="opening_stock",
            idempotency_key="scaled-open-123456",
        ),
    )
    assert opened.level.on_hand_quantity == 250_000
    assert opened.level.availability_state == "backorder"
    await session.commit()
    negative = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=opened.level.version,
            quantity_delta=-500_000,
            reason_code="damaged",
            idempotency_key="scaled-damage-1234",
        ),
    )
    assert negative.level.on_hand_quantity == -250_000
    assert negative.level.availability_state == "backorder"
    await session.commit()
    assert (
        await service.variant_availability(context, product.id, variant.id)
    ).availability_state == "backorder"
    with pytest.raises(InventoryValidationError, match="Negative"):
        await service.update_level(
            context,
            level.id,
            LevelUpdateRequest(expected_version=negative.level.version, allow_backorder=False),
        )
    restored = await service.adjust(
        context,
        level.id,
        AdjustmentRequest(
            expected_version=negative.level.version,
            quantity_delta=250_000,
            reason_code="returned",
            idempotency_key="scaled-return-1234",
        ),
    )
    assert restored.level.on_hand_quantity == 0
    archived = await service.archive_location(context, location.id, location.version)
    assert archived.status == "archived"
    assert (
        await service.variant_availability(context, product.id, variant.id)
    ).availability_state == "out_of_stock"
    assert (
        await service.archive_location(context, location.id, archived.version)
    ).version == archived.version
    with pytest.raises(IntegrityError) as error:
        async with session.begin_nested():
            await session.execute(
                sa.text(
                    "INSERT INTO inventory_locations (store_id,code,name,fulfillment_priority) "
                    "VALUES (:store,'METER','Reserved',0)"
                ),
                {"store": store.id},
            )
    assert "uq_inventory_locations_store_code" in str(error.value)


async def test_transfer_denials_order_and_transaction_rollback(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, context = await _store_actor(session)
    product, variant = await _variant(session, store.id)
    _foreign, foreign_context = await _store_actor(session)
    service = InventoryService(session)
    source_location = await service.create_location(
        context, LocationCreateRequest(code="SOURCE", name="Source")
    )
    destination_location = await service.create_location(
        context, LocationCreateRequest(code="DEST", name="Destination")
    )
    foreign_location = await service.create_location(
        foreign_context, LocationCreateRequest(code="FOREIGN", name="Foreign")
    )
    source = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=source_location.id, product_id=product.id, variant_id=variant.id
        ),
    )
    destination = await service.initialize_level(
        context,
        LevelCreateRequest(
            location_id=destination_location.id, product_id=product.id, variant_id=variant.id
        ),
    )
    foreign_product, foreign_variant = await _variant(session, foreign_context.store_id)
    foreign_level = await service.initialize_level(
        foreign_context,
        LevelCreateRequest(
            location_id=foreign_location.id,
            product_id=foreign_product.id,
            variant_id=foreign_variant.id,
        ),
    )
    opened = await service.adjust(
        context,
        source.id,
        AdjustmentRequest(
            expected_version=source.version,
            quantity_delta=1_000_000,
            reason_code="opening_stock",
            idempotency_key="transfer-source-open",
        ),
    )
    payload = TransferRequest(
        source_level_id=source.id,
        destination_level_id=destination.id,
        expected_source_version=opened.level.version,
        expected_destination_version=destination.version,
        quantity=1_000_000,
        idempotency_key="ordered-transfer-key",
    )
    with pytest.raises(InventoryNotFoundError):
        await service.transfer(
            context,
            payload.model_copy(
                update={
                    "destination_level_id": foreign_level.id,
                    "idempotency_key": "foreign-transfer-key",
                }
            ),
        )
    with pytest.raises(InventoryValidationError, match="Insufficient"):
        await service.transfer(
            context,
            payload.model_copy(
                update={
                    "quantity": 2_000_000,
                    "idempotency_key": "insufficient-transfer",
                }
            ),
        )
    locations_locked: list[UUID] = []
    levels_locked: list[UUID] = []
    original_location = service.repo.location
    original_level = service.repo.level

    async def record_location(
        store_id: UUID, location_id: UUID, *, lock: bool = False
    ) -> InventoryLocation | None:
        if lock:
            locations_locked.append(location_id)
        return await original_location(store_id, location_id, lock=lock)

    async def record_level(
        store_id: UUID, level_id: UUID, *, lock: bool = False
    ) -> InventoryLevel | None:
        if lock:
            levels_locked.append(level_id)
        return await original_level(store_id, level_id, lock=lock)

    monkeypatch.setattr(service.repo, "location", record_location)
    monkeypatch.setattr(service.repo, "level", record_level)
    before = (await _count(session, InventoryMovement), await _count(session, AuditLog))
    with pytest.raises(RuntimeError, match="rollback transfer"):
        async with session.begin_nested():
            await service.transfer(context, payload)
            await session.flush()
            raise RuntimeError("rollback transfer")
    assert locations_locked == sorted((source_location.id, destination_location.id))
    assert levels_locked == [
        item.id for item in sorted((source, destination), key=lambda item: item.location_id)
    ]
    assert (await _count(session, InventoryMovement), await _count(session, AuditLog)) == before
    source_row = await service.repo.level(context.store_id, source.id)
    destination_row = await service.repo.level(context.store_id, destination.id)
    assert source_row is not None and destination_row is not None
    await session.refresh(source_row)
    await session.refresh(destination_row)
    assert (source_row.on_hand_quantity, destination_row.on_hand_quantity) == (1_000_000, 0)
    assert await service.repo.operation(context.store_id, payload.idempotency_key) is None
    archived = await service.archive_location(
        context, destination_location.id, destination_location.version
    )
    assert archived.status == "archived"
    with pytest.raises(InventoryValidationError, match="Archived"):
        await service.transfer(context, payload)


async def test_concurrent_adjustments_serialize_and_reject_stale() -> None:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory.begin() as setup:
            store, context = await _store_actor(setup)
            product, variant = await _variant(setup, store.id)
            service = InventoryService(setup)
            location = await service.create_location(
                context, LocationCreateRequest(code="CONCURRENT", name="Concurrent")
            )
            level = await service.initialize_level(
                context,
                LevelCreateRequest(
                    location_id=location.id, product_id=product.id, variant_id=variant.id
                ),
            )

        async def attempt(key: str) -> object:
            async with factory.begin() as transaction:
                return await InventoryService(transaction).adjust(
                    context,
                    level.id,
                    AdjustmentRequest(
                        expected_version=level.version,
                        quantity_delta=1_000_000,
                        reason_code="manual_increase",
                        idempotency_key=key,
                    ),
                )

        outcomes = await asyncio.gather(
            attempt("concurrent-first-key"),
            attempt("concurrent-second-key"),
            return_exceptions=True,
        )
        assert sum(not isinstance(item, BaseException) for item in outcomes) == 1
        assert sum(isinstance(item, InventoryConflictError) for item in outcomes) == 1
        async with factory() as check:
            stored = await InventoryService(check).level(context, level.id)
            assert stored.version == level.version + 1
            assert stored.on_hand_quantity == 1_000_000
            assert (
                await check.scalar(
                    sa.select(sa.func.count())
                    .select_from(InventoryMovement)
                    .where(
                        InventoryMovement.store_id == store.id,
                        InventoryMovement.inventory_level_id == level.id,
                    )
                )
                == 1
            )
            assert (
                await check.scalar(
                    sa.select(sa.func.count())
                    .select_from(AuditLog)
                    .where(
                        AuditLog.store_id == store.id,
                        AuditLog.action == "inventory.stock_adjusted",
                    )
                )
                == 1
            )
    finally:
        await engine.dispose()
