import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.sql import Executable

from app import models  # noqa: F401 -- register all models for metadata comparison
from app.api.v1.routes.catalog import require_product_read
from app.api.v1.routes.variants import router
from app.core.config import get_settings, validate_database_url
from app.database.base import Base
from app.database.session import get_database_session
from app.models.audit_log import AuditLog
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant_value import ProductVariantValue
from app.models.store import Store
from app.models.user import User
from app.schemas.catalog import ProductCreateRequest, ProductUpdateRequest
from app.schemas.variants import (
    CombinationRequest,
    GenerateVariantsRequest,
    OptionCreateRequest,
    OptionValueCreateRequest,
    OptionValuesChoice,
    VariantArchiveRequest,
    VariantCreateRequest,
    VariantSelectionInput,
    VariantUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, StoreRole
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogValidationError,
    ProductActivationUnavailableError,
)
from app.services.variants import VariantService

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE3DA_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3DA_RUNTIME_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 3D-A PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE3DA_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 3D-A disposable-test opt-in is required")
    expected = os.getenv("PHASE3DA_EXPECTED_DATABASE", "")
    if not expected.startswith("phase3da_test_") or not expected.removeprefix("phase3da_test_"):
        raise RuntimeError("Expected database must have a unique phase3da_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 3D-A test URL", url, role, False)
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
                            "inet_server_addr()::text, "
                            "inet_server_port(), (SELECT oid FROM pg_database "
                            "WHERE datname = current_database())"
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
            _scalar(
                MIGRATION_URL,
                "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'alembic_version'",
            )
        )
        == 0
    )


async def _scalar(url: str, statement: str) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(sa.text(statement))
    finally:
        await engine.dispose()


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


def context(
    store: Store, user: User, role: StoreRole = StoreRole.PRODUCT_MANAGER
) -> StoreAccessContext:
    return StoreAccessContext(
        store_id=store.id,
        principal_user_id=user.id,
        role=role,
        permissions=ROLE_PERMISSIONS[role],
        authorization_scope="store",
    )


async def metadata_differences(connection: AsyncConnection) -> list[Any]:
    def compare(sync_connection: sa.Connection) -> list[Any]:
        migration_context = MigrationContext.configure(
            sync_connection,
            opts={"compare_type": True, "compare_server_default": True},
        )
        return compare_metadata(migration_context, Base.metadata)

    return await connection.run_sync(compare)


async def test_schema_metadata_grants_and_uuidv7() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            assert await metadata_differences(connection) == []
            grants = await connection.execute(
                sa.text("""
                SELECT
                    has_table_privilege('commerce_runtime', 'selling_units', 'SELECT'),
                    has_table_privilege('commerce_runtime', 'selling_units', 'INSERT'),
                    has_table_privilege('commerce_runtime', 'product_variant_values', 'INSERT'),
                    has_table_privilege('commerce_runtime', 'product_variant_values', 'UPDATE'),
                    has_table_privilege('commerce_runtime', 'product_variant_values', 'DELETE'),
                    has_column_privilege('commerce_runtime', 'product_variants', 'sku', 'UPDATE'),
                    has_column_privilege('commerce_runtime', 'product_variants',
                                         'combination_key', 'UPDATE'),
                    has_schema_privilege('commerce_runtime', 'public', 'CREATE')
            """)
            )
            assert grants.one() == (True, False, True, False, False, True, False, False)
            update_columns = {
                "product_options": (
                    {
                        "display_name",
                        "sort_position",
                        "status",
                        "version",
                        "updated_at",
                        "archived_at",
                    },
                    {"id", "store_id", "product_id", "code", "created_at"},
                ),
                "product_option_values": (
                    {
                        "display_name",
                        "sort_position",
                        "status",
                        "version",
                        "updated_at",
                        "archived_at",
                    },
                    {"id", "store_id", "product_id", "option_id", "code", "created_at"},
                ),
                "product_variants": (
                    {
                        "sku",
                        "barcode",
                        "barcode_type",
                        "status",
                        "version",
                        "selling_unit_code",
                        "minimum_quantity",
                        "quantity_step",
                        "quantity_scale",
                        "updated_at",
                        "archived_at",
                    },
                    {"id", "store_id", "product_id", "combination_key", "created_at", "deleted_at"},
                ),
            }
            for table_name, (allowed, denied) in update_columns.items():
                assert await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', :table_name, 'SELECT')"
                    ),
                    {"table_name": table_name},
                )
                assert await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', :table_name, 'INSERT')"
                    ),
                    {"table_name": table_name},
                )
                assert not await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', :table_name, 'UPDATE')"
                    ),
                    {"table_name": table_name},
                )
                for column_name in allowed | denied:
                    actual = await connection.scalar(
                        sa.text(
                            "SELECT has_column_privilege('commerce_runtime', :table_name, "
                            ":column_name, 'UPDATE')"
                        ),
                        {"table_name": table_name, "column_name": column_name},
                    )
                    assert actual is (column_name in allowed), (table_name, column_name)
            for privilege in ("SELECT", "INSERT"):
                assert await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', "
                        "'product_variant_values', :privilege)"
                    ),
                    {"privilege": privilege},
                )
            for privilege in ("UPDATE", "DELETE"):
                assert not await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', "
                        "'product_variant_values', :privilege)"
                    ),
                    {"privilege": privilege},
                )
    finally:
        await engine.dispose()


async def test_default_option_variant_lifecycle_and_audit(session: AsyncSession) -> None:
    store = await add_store(session, "variants-lifecycle")
    user = await add_user(session, "variants-lifecycle@example.com")
    own = context(store, user)
    product = await CatalogService(session).create_product(
        context=own, payload=ProductCreateRequest(name="Garment", slug="garment")
    )
    service = VariantService(session)
    default = await service.create_variant(
        context=own,
        product_id=product.id,
        payload=VariantCreateRequest(expected_product_version=product.version, sku="simple-1"),
    )
    assert default.combination_key == "" and default.status == "draft"
    assert default.sku == "SIMPLE-1"
    assert (
        await session.scalar(sa.text("SELECT uuid_extract_version(:id)"), {"id": default.id}) == 7
    )
    assert (
        await session.scalar(
            sa.text("SELECT pg_typeof(created_at)::text FROM product_variants WHERE id = :id"),
            {"id": default.id},
        )
        == "timestamp with time zone"
    )
    with pytest.raises(CatalogValidationError, match="default variant"):
        await service.create_option(
            context=own,
            product_id=product.id,
            payload=OptionCreateRequest(
                expected_product_version=product.version, code="color", display_name="Color"
            ),
        )
    with pytest.raises(ProductActivationUnavailableError):
        await CatalogService(session).update_product(
            context=own,
            product_id=product.id,
            payload=ProductUpdateRequest(expected_version=product.version, status="active"),
        )
    with pytest.raises(CatalogValidationError, match="Archive product variants"):
        await CatalogService(session).archive_product(
            context=own,
            product_id=product.id,
            expected_version=product.version,
        )
    await service.archive_variant(
        context=own,
        product_id=product.id,
        variant_id=default.id,
        payload=VariantArchiveRequest(
            expected_product_version=product.version, expected_variant_version=default.version
        ),
    )
    color = await service.create_option(
        context=own,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=product.version, code="color", display_name="Color"
        ),
    )
    black = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=color.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=color.version,
            code="black",
            display_name="Black",
        ),
    )
    medium = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=color.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=color.version,
            code="white",
            display_name="White",
        ),
    )
    with pytest.raises(CatalogValidationError, match="every active option"):
        await service.create_variant(
            context=own,
            product_id=product.id,
            payload=VariantCreateRequest(expected_product_version=product.version),
        )
    variant = await service.create_variant(
        context=own,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            selections=[VariantSelectionInput(option_id=color.id, value_id=black.id)],
            sku="black-m",
            barcode="00000000",
            barcode_type="gtin",
            selling_unit_code="set",
            minimum_quantity=Decimal("1"),
            quantity_step=Decimal("1"),
        ),
    )
    duplicate_barcode = await session.begin_nested()
    with pytest.raises(CatalogConflictError):
        await service.create_variant(
            context=own,
            product_id=product.id,
            payload=VariantCreateRequest(
                expected_product_version=product.version,
                selections=[VariantSelectionInput(option_id=color.id, value_id=medium.id)],
                barcode="00000000",
                barcode_type="gtin",
            ),
        )
    await duplicate_barcode.rollback()
    with pytest.raises(CatalogConflictError):
        await service.create_variant(
            context=own,
            product_id=product.id,
            payload=VariantCreateRequest(
                expected_product_version=product.version,
                selections=[VariantSelectionInput(option_id=color.id, value_id=black.id)],
            ),
        )
    with pytest.raises(CatalogValidationError, match="referencing variants"):
        await service.archive_value(
            context=own,
            product_id=product.id,
            option_id=color.id,
            value_id=black.id,
            expected_product_version=product.version,
            expected_option_version=color.version,
            expected_version=black.version,
        )
    with pytest.raises(CatalogValidationError, match="referencing variants"):
        await service.archive_option(
            context=own,
            product_id=product.id,
            option_id=color.id,
            expected_product_version=product.version,
            expected_version=color.version,
        )
    with pytest.raises(CatalogConflictError):
        await service.update_variant(
            context=own,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantUpdateRequest(
                expected_product_version=product.version - 1,
                expected_variant_version=variant.version,
                sku="stale",
            ),
        )
    assert await service.list_values(context=own, product_id=product.id, option_id=color.id) == [
        black,
        medium,
    ]
    await service.archive_variant(
        context=own,
        product_id=product.id,
        variant_id=variant.id,
        payload=VariantArchiveRequest(
            expected_product_version=product.version, expected_variant_version=variant.version
        ),
    )
    with pytest.raises(CatalogConflictError):
        await service.update_variant(
            context=own,
            product_id=product.id,
            variant_id=variant.id,
            payload=VariantUpdateRequest(
                expected_product_version=product.version,
                expected_variant_version=variant.version,
                sku="new",
            ),
        )
    savepoint = await session.begin_nested()
    with pytest.raises(CatalogConflictError):
        await service.create_variant(
            context=own,
            product_id=product.id,
            payload=VariantCreateRequest(
                expected_product_version=product.version,
                selections=[VariantSelectionInput(option_id=color.id, value_id=medium.id)],
                sku="black-m",
            ),
        )
    await savepoint.rollback()
    await session.flush()
    actions = set(
        await session.scalars(sa.select(AuditLog.action).where(AuditLog.store_id == store.id))
    )
    assert {
        "product_option.created",
        "product_option_value.created",
        "product_variant.created",
        "product_variant.archived",
    } <= actions
    assert "product_option.archived" not in actions


async def test_preview_generation_search_and_platform_scope(session: AsyncSession) -> None:
    store = await add_store(session, "variants-generation")
    user = await add_user(session, "variants-generation@example.com")
    own = context(store, user)
    platform = StoreAccessContext(
        store_id=store.id,
        principal_user_id=user.id,
        role=None,
        permissions=frozenset(ROLE_PERMISSIONS[StoreRole.STORE_OWNER]),
        authorization_scope="platform",
    )
    product = await CatalogService(session).create_product(
        context=own, payload=ProductCreateRequest(name="Fabric", slug="fabric")
    )
    service = VariantService(session)
    option = await service.create_option(
        context=platform,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=product.version, code="material", display_name="Material"
        ),
    )
    cotton = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="cotton",
            display_name="Cotton",
        ),
    )
    linen = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="linen",
            display_name="Linen",
        ),
    )
    choices = CombinationRequest(
        choices=[OptionValuesChoice(option_id=option.id, value_ids=[cotton.id, linen.id])]
    )
    preview = await service.preview_combinations(
        context=own, product_id=product.id, payload=choices
    )
    assert [row.status for row in preview.items] == ["missing", "missing"]
    excessive = CombinationRequest(
        choices=[
            OptionValuesChoice(option_id=uuid4(), value_ids=[uuid4() for _ in range(9)]),
            OptionValuesChoice(option_id=uuid4(), value_ids=[uuid4() for _ in range(9)]),
            OptionValuesChoice(option_id=uuid4(), value_ids=[uuid4() for _ in range(7)]),
        ]
    )
    with pytest.raises(CatalogValidationError, match="At most 500"):
        await service.generate_variants(
            context=own,
            product_id=product.id,
            payload=GenerateVariantsRequest(
                expected_product_version=product.version, choices=excessive.choices
            ),
        )
    assert product.version == preview.product_version
    first_choices = [OptionValuesChoice(option_id=option.id, value_ids=[cotton.id])]
    generated = await service.generate_variants(
        context=own,
        product_id=product.id,
        payload=GenerateVariantsRequest(
            expected_product_version=product.version, choices=first_choices
        ),
    )
    assert [row.status for row in generated.items] == ["created"]
    assert generated.product_version == preview.product_version + 1
    mixed = await service.generate_variants(
        context=own,
        product_id=product.id,
        payload=GenerateVariantsRequest(
            expected_product_version=product.version, choices=choices.choices
        ),
    )
    assert [row.status for row in mixed.items] == ["already_existing", "created"]
    assert mixed.product_version == generated.product_version + 1
    await session.flush()
    generated_events = await session.scalar(
        sa.select(sa.func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.store_id == store.id,
            AuditLog.action == "product_variants.generated",
        )
    )
    assert generated_events == 2
    repeated = await service.generate_variants(
        context=own,
        product_id=product.id,
        payload=GenerateVariantsRequest(
            expected_product_version=product.version, choices=choices.choices
        ),
    )
    assert [row.status for row in repeated.items] == ["already_existing", "already_existing"]
    assert repeated.product_version == mixed.product_version == product.version
    invalid = await service.generate_variants(
        context=own,
        product_id=product.id,
        payload=GenerateVariantsRequest(
            expected_product_version=product.version,
            choices=[OptionValuesChoice(option_id=option.id, value_ids=[uuid4()])],
        ),
    )
    assert [row.status for row in invalid.items] == ["invalid"]
    assert invalid.product_version == mixed.product_version == product.version
    await session.flush()
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.store_id == store.id,
                AuditLog.action == "product_variants.generated",
            )
        )
        == generated_events
    )
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.store_id == store.id,
                AuditLog.action == "product_variant.created",
            )
        )
        == 2
    )
    with pytest.raises(CatalogConflictError):
        await service.generate_variants(
            context=own,
            product_id=product.id,
            payload=GenerateVariantsRequest(
                expected_product_version=generated.product_version, choices=choices.choices
            ),
        )
    variants = await service.search_variants(
        context=own,
        product_id=product.id,
        status="draft",
        sku=None,
        barcode=None,
        option_value_id=cotton.id,
        selling_unit_code="item",
        missing_sku=True,
        missing_barcode=True,
        after_id=None,
        limit=10,
    )
    assert len(variants) == 1
    assert (
        await session.scalar(
            sa.select(AuditLog.authorization_scope).where(
                AuditLog.action == "product_option.created", AuditLog.subject_id == option.id
            )
        )
        == "platform"
    )
    viewer = context(store, user, StoreRole.VIEWER)
    with pytest.raises(PermissionError):
        await service.create_option(
            context=viewer,
            product_id=product.id,
            payload=OptionCreateRequest(
                expected_product_version=product.version, code="denied", display_name="Denied"
            ),
        )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[require_product_read] = lambda: own

    async def database_override() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_database_session] = database_override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        endpoint = f"/admin/stores/{store.id}/variants"
        first = await client.get(endpoint, params={"limit": 1, "product_id": str(product.id)})
        assert first.status_code == 200
        assert first.json()["next_cursor"] is not None
        mismatched = await client.get(
            endpoint,
            params={
                "limit": 1,
                "product_id": str(product.id),
                "cursor": first.json()["next_cursor"],
                "missing_sku": True,
            },
        )
        assert mismatched.status_code == 400
        malformed = await client.get(endpoint, params={"cursor": "a"})
        assert malformed.status_code == 400
        second = await client.get(
            endpoint,
            params={
                "limit": 1,
                "product_id": str(product.id),
                "cursor": first.json()["next_cursor"],
            },
        )
        assert second.status_code == 200
        assert second.json()["items"][0]["id"] != first.json()["items"][0]["id"]
    await service.archive_variant(
        context=own,
        product_id=product.id,
        variant_id=variants[0].id,
        payload=VariantArchiveRequest(
            expected_product_version=product.version,
            expected_variant_version=variants[0].version,
        ),
    )
    archived_version = product.version
    archived_conflict = await service.generate_variants(
        context=own,
        product_id=product.id,
        payload=GenerateVariantsRequest(
            expected_product_version=archived_version, choices=choices.choices
        ),
    )
    assert [row.status for row in archived_conflict.items] == [
        "archived_conflict",
        "already_existing",
    ]
    assert archived_conflict.product_version == product.version == archived_version
    await session.flush()
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.store_id == store.id,
                AuditLog.action == "product_variants.generated",
            )
        )
        == generated_events
    )


async def test_option_mutation_and_audit_roll_back_together(session: AsyncSession) -> None:
    store = await add_store(session, "variants-rollback")
    user = await add_user(session, "variants-rollback@example.com")
    own = context(store, user)
    product = await CatalogService(session).create_product(
        context=own, payload=ProductCreateRequest(name="Rollback", slug="rollback")
    )
    store_id = store.id
    original_version = product.version
    await session.flush()
    savepoint = await session.begin_nested()
    await VariantService(session).create_option(
        context=own,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=original_version,
            code="temporary",
            display_name="Temporary",
        ),
    )
    await session.flush()
    await savepoint.rollback()
    session.expire_all()
    await session.refresh(product)
    assert product.version == original_version
    assert (
        await session.scalar(
            sa.select(ProductOption.id).where(
                ProductOption.store_id == store_id,
                ProductOption.product_id == product.id,
                ProductOption.code == "temporary",
            )
        )
        is None
    )
    assert (
        await session.scalar(
            sa.select(AuditLog.id).where(
                AuditLog.store_id == store_id,
                AuditLog.action == "product_option.created",
            )
        )
        is None
    )


async def test_direct_runtime_lifecycles_are_one_way(session: AsyncSession) -> None:
    store = await add_store(session, "variants-one-way")
    user = await add_user(session, "variants-one-way@example.com")
    own = context(store, user)
    product = await CatalogService(session).create_product(
        context=own, payload=ProductCreateRequest(name="One way", slug="one-way")
    )
    service = VariantService(session)
    option = await service.create_option(
        context=own,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=product.version, code="color", display_name="Color"
        ),
    )
    value = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="blue",
            display_name="Blue",
        ),
    )
    variant = await service.create_variant(
        context=own,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            selections=[VariantSelectionInput(option_id=option.id, value_id=value.id)],
        ),
    )
    await session.execute(
        sa.text("UPDATE product_variants SET status = 'active' WHERE id = :id"),
        {"id": variant.id},
    )
    assert (
        await session.scalar(
            sa.text("SELECT status FROM product_variants WHERE id = :id"), {"id": variant.id}
        )
        == "active"
    )
    for table_name, row_id in (
        ("product_variants", variant.id),
        ("product_option_values", value.id),
        ("product_options", option.id),
    ):
        await session.execute(
            sa.text(
                f"UPDATE {table_name} SET status = 'archived', archived_at = CURRENT_TIMESTAMP "
                "WHERE id = :id"
            ),
            {"id": row_id},
        )
        assert (
            await session.scalar(
                sa.text(f"SELECT status FROM {table_name} WHERE id = :id"), {"id": row_id}
            )
            == "archived"
        )
    await session.refresh(option)
    default = await service.create_variant(
        context=own,
        product_id=product.id,
        payload=VariantCreateRequest(expected_product_version=product.version),
    )
    assert default.combination_key == ""
    for table_name, row_id, next_status in (
        ("product_options", option.id, "active"),
        ("product_option_values", value.id, "active"),
        ("product_variants", variant.id, "draft"),
        ("product_variants", variant.id, "active"),
    ):
        before = (
            await session.execute(
                sa.text(f"SELECT status, archived_at, version FROM {table_name} WHERE id = :id"),
                {"id": row_id},
            )
        ).one()
        savepoint = await session.begin_nested()
        with pytest.raises(IntegrityError):
            await session.execute(
                sa.text(
                    f"UPDATE {table_name} SET status = :status, archived_at = NULL WHERE id = :id"
                ),
                {"id": row_id, "status": next_status},
            )
        await savepoint.rollback()
        after = (
            await session.execute(
                sa.text(f"SELECT status, archived_at, version FROM {table_name} WHERE id = :id"),
                {"id": row_id},
            )
        ).one()
        assert after == before and after.status == "archived"
    await session.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    assert (
        await session.scalar(
            sa.text("SELECT status FROM product_variants WHERE id = :id"), {"id": default.id}
        )
        == "draft"
    )


async def test_composite_constraints_and_deferred_combination_guard(session: AsyncSession) -> None:
    store = await add_store(session, "variants-db")
    other = await add_store(session, "variants-db-other")
    user = await add_user(session, "variants-db@example.com")
    own = context(store, user)
    foreign = context(other, user)
    service = VariantService(session)
    product = await CatalogService(session).create_product(
        context=own, payload=ProductCreateRequest(name="Product", slug="product")
    )
    other_product = await CatalogService(session).create_product(
        context=foreign, payload=ProductCreateRequest(name="Other", slug="other")
    )
    option = await service.create_option(
        context=own,
        product_id=product.id,
        payload=OptionCreateRequest(
            expected_product_version=product.version, code="size", display_name="Size"
        ),
    )
    value = await service.create_value(
        context=own,
        product_id=product.id,
        option_id=option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=product.version,
            expected_option_version=option.version,
            code="small",
            display_name="Small",
        ),
    )
    foreign_option = await service.create_option(
        context=foreign,
        product_id=other_product.id,
        payload=OptionCreateRequest(
            expected_product_version=other_product.version, code="size", display_name="Size"
        ),
    )
    foreign_value = await service.create_value(
        context=foreign,
        product_id=other_product.id,
        option_id=foreign_option.id,
        payload=OptionValueCreateRequest(
            expected_product_version=other_product.version,
            expected_option_version=foreign_option.version,
            code="small",
            display_name="Small",
        ),
    )
    variant = await service.create_variant(
        context=own,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version,
            selections=[VariantSelectionInput(option_id=option.id, value_id=value.id)],
        ),
    )
    await session.flush()

    async def reject(
        statement: Executable,
        parameters: dict[str, object] | None = None,
        deferred: bool = False,
    ) -> None:
        savepoint = await session.begin_nested()
        with pytest.raises(IntegrityError):
            await session.execute(statement, parameters or {})
            if deferred:
                await session.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
        await savepoint.rollback()

    await reject(
        sa.text("""
        INSERT INTO product_variant_values (store_id, product_id, variant_id, option_id, value_id)
        VALUES (:store, :product, :variant, :option, :value)
    """),
        {
            "store": store.id,
            "product": product.id,
            "variant": variant.id,
            "option": option.id,
            "value": foreign_value.id,
        },
    )
    await reject(
        sa.text("""
        INSERT INTO product_variant_values (store_id, product_id, variant_id, option_id, value_id)
        VALUES (:store, :product, :variant, :option, :value)
    """),
        {
            "store": store.id,
            "product": product.id,
            "variant": variant.id,
            "option": option.id,
            "value": value.id,
        },
    )
    await reject(
        sa.text("""
        INSERT INTO product_variant_values (store_id, product_id, variant_id, option_id, value_id)
        VALUES (:store, :product, :variant, :option, :value)
    """),
        {
            "store": other.id,
            "product": other_product.id,
            "variant": variant.id,
            "option": foreign_option.id,
            "value": foreign_value.id,
        },
    )
    await reject(
        sa.text("""
        INSERT INTO product_variants (store_id, product_id, combination_key)
        VALUES (:store, :product, 'false')
    """),
        {"store": store.id, "product": product.id},
        deferred=True,
    )
    await reject(
        sa.text("""
        INSERT INTO product_variants (store_id, product_id, combination_key)
        VALUES (:store, :product, :key)
    """),
        {"store": store.id, "product": product.id, "key": variant.combination_key},
    )
    await reject(
        sa.text("""
        INSERT INTO product_variants
            (store_id, product_id, combination_key, quantity_scale, selling_unit_code)
        VALUES (:store, :product, 'invalid-scale', 1, 'item')
    """),
        {"store": store.id, "product": product.id},
    )
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(ProductVariantValue)
            .where(ProductVariantValue.variant_id == variant.id)
        )
        == 1
    )


async def test_option_and_value_limits_with_concurrent_requests() -> None:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory.begin() as session:
            store = await add_store(session, "variants-limits")
            user = await add_user(session, "variants-limits@example.com")
            own = context(store, user)
            product = await CatalogService(session).create_product(
                context=own, payload=ProductCreateRequest(name="Limited", slug="limited")
            )
            service = VariantService(session)
            option = None
            for index in range(4):
                option = await service.create_option(
                    context=own,
                    product_id=product.id,
                    payload=OptionCreateRequest(
                        expected_product_version=product.version,
                        code=f"option-{index}",
                        display_name=f"Option {index}",
                    ),
                )
            await session.flush()
            product_id, store_id, user_id, version = product.id, store.id, user.id, product.version
            assert option is not None
            option_id, option_version = option.id, option.version

        async def create_option(index: int) -> str:
            async with factory.begin() as session:
                own = StoreAccessContext(
                    store_id=store_id,
                    principal_user_id=user_id,
                    role=StoreRole.PRODUCT_MANAGER,
                    permissions=ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER],
                    authorization_scope="store",
                )
                try:
                    await VariantService(session).create_option(
                        context=own,
                        product_id=product_id,
                        payload=OptionCreateRequest(
                            expected_product_version=version,
                            code=f"racing-{index}",
                            display_name=f"Racing {index}",
                        ),
                    )
                    return "created"
                except CatalogConflictError:
                    return "stale"

        assert sorted(await asyncio.gather(create_option(1), create_option(2))) == [
            "created",
            "stale",
        ]
        async with factory.begin() as session:
            own = StoreAccessContext(
                store_id=store_id,
                principal_user_id=user_id,
                role=StoreRole.PRODUCT_MANAGER,
                permissions=ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER],
                authorization_scope="store",
            )
            product = await CatalogService(session).get_product(context=own, product_id=product_id)
            with pytest.raises(CatalogValidationError, match="five active options"):
                await VariantService(session).create_option(
                    context=own,
                    product_id=product_id,
                    payload=OptionCreateRequest(
                        expected_product_version=product.version,
                        code="too-many",
                        display_name="Too many",
                    ),
                )
            session.add_all(
                [
                    ProductOptionValue(
                        store_id=store_id,
                        product_id=product_id,
                        option_id=option_id,
                        code=f"value-{index}",
                        display_name=f"Value {index}",
                    )
                    for index in range(99)
                ]
            )
            await session.flush()
            product_version = product.version

        async def create_value(index: int) -> str:
            async with factory.begin() as session:
                own = StoreAccessContext(
                    store_id=store_id,
                    principal_user_id=user_id,
                    role=StoreRole.PRODUCT_MANAGER,
                    permissions=ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER],
                    authorization_scope="store",
                )
                try:
                    await VariantService(session).create_value(
                        context=own,
                        product_id=product_id,
                        option_id=option_id,
                        payload=OptionValueCreateRequest(
                            expected_product_version=product_version,
                            expected_option_version=option_version,
                            code=f"racing-value-{index}",
                            display_name=f"Racing value {index}",
                        ),
                    )
                    return "created"
                except CatalogConflictError:
                    return "stale"

        assert sorted(await asyncio.gather(create_value(1), create_value(2))) == [
            "created",
            "stale",
        ]
        async with factory.begin() as session:
            own = StoreAccessContext(
                store_id=store_id,
                principal_user_id=user_id,
                role=StoreRole.PRODUCT_MANAGER,
                permissions=ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER],
                authorization_scope="store",
            )
            product = await CatalogService(session).get_product(context=own, product_id=product_id)
            option = await VariantService(session)._repository.get_option(
                context=own, product_id=product_id, option_id=option_id
            )
            assert option is not None
            with pytest.raises(CatalogValidationError, match="100 active values"):
                await VariantService(session).create_value(
                    context=own,
                    product_id=product_id,
                    option_id=option_id,
                    payload=OptionValueCreateRequest(
                        expected_product_version=product.version,
                        expected_option_version=option.version,
                        code="too-many",
                        display_name="Too many",
                    ),
                )
    finally:
        await engine.dispose()


@pytest.mark.parametrize("case", ["missing_opt_in", "wrong_name", "mismatched_database"])
def test_disposable_preflight_refuses_unsafe_configuration(
    monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    monkeypatch.setenv("PHASE3DA_DISPOSABLE_TEST_OPT_IN", "yes")
    monkeypatch.setenv("PHASE3DA_EXPECTED_DATABASE", "phase3da_test_safety")
    migration = "postgresql+asyncpg://commerce_migration:placeholder@localhost/phase3da_test_safety"
    runtime = "postgresql+asyncpg://commerce_runtime:placeholder@localhost/phase3da_test_safety"
    if case == "missing_opt_in":
        monkeypatch.delenv("PHASE3DA_DISPOSABLE_TEST_OPT_IN")
    elif case == "wrong_name":
        monkeypatch.setenv("PHASE3DA_EXPECTED_DATABASE", "commerce")
    else:
        runtime = runtime.replace("phase3da_test_safety", "commerce")
    monkeypatch.setitem(globals(), "MIGRATION_URL", migration)
    monkeypatch.setitem(globals(), "RUNTIME_URL", runtime)
    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(preflight_disposable_database())
