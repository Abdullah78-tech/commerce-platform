import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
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
from app.models.audit_log import AuditLog
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.store import Store
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.schemas.catalog import (
    AssignmentInput,
    CategoryCreateRequest,
    CategoryMoveRequest,
    CategoryUpdateRequest,
    CollectionCreateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, Permission, StoreRole
from app.security.principal import VerifiedPrincipal
from app.services.authorization import AccessDeniedError, AuthorizationService
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogValidationError,
    ProductActivationUnavailableError,
)

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE3C_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3C_RUNTIME_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 3C PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE3C_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 3C disposable-test opt-in is required")
    expected = os.getenv("PHASE3C_EXPECTED_DATABASE", "")
    if not expected.startswith("phase3c_test_") or not expected.removeprefix("phase3c_test_"):
        raise RuntimeError("Expected database must have a unique phase3c_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 3C test URL", url, role, False)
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


async def _scalar(url: str, statement: str) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            return await connection.scalar(sa.text(statement))
    finally:
        await engine.dispose()


async def add_user(session: AsyncSession, email: str) -> User:
    user = User(email=email)
    session.add(user)
    await session.flush()
    return user


def context(store: Store, user: User, role: StoreRole) -> StoreAccessContext:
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


async def test_schema_metadata_runtime_grants_and_database_isolation() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            assert await metadata_differences(connection) == []
            lengths = (
                await connection.execute(
                    sa.text("""
                        SELECT table_name, column_name, character_maximum_length
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name IN ('categories', 'collections', 'products')
                          AND column_name IN ('name', 'slug')
                    """)
                )
            ).all()
            assert {(table, column): length for table, column, length in lengths} == {
                (table, column): length
                for table in ("categories", "collections", "products")
                for column, length in (("name", 250), ("slug", 160))
            }
            grants = await connection.scalar(
                sa.text("""
                    SELECT bool_and(
                        has_table_privilege('commerce_runtime', table_name, 'SELECT')
                        AND has_table_privilege('commerce_runtime', table_name, 'INSERT')
                        AND has_table_privilege('commerce_runtime', table_name, 'UPDATE')
                        AND NOT has_table_privilege('commerce_runtime', table_name, 'DELETE')
                    )
                    FROM unnest(ARRAY[
                        'categories', 'collections', 'products',
                        'product_category_assignments', 'product_collection_assignments'
                    ]) AS granted(table_name)
                """)
            )
            assert grants
    finally:
        await engine.dispose()

    runtime = create_async_engine(RUNTIME_URL)
    try:
        async with runtime.begin() as connection:
            first_store = await connection.scalar(
                sa.text(
                    "INSERT INTO stores (name, slug) VALUES ('DB A', 'catalog-db-a') RETURNING id"
                )
            )
            second_store = await connection.scalar(
                sa.text(
                    "INSERT INTO stores (name, slug) VALUES ('DB B', 'catalog-db-b') RETURNING id"
                )
            )
            actor = await connection.scalar(
                sa.text("INSERT INTO users (email) VALUES ('catalog-db@example.com') RETURNING id")
            )
            product = await connection.scalar(
                sa.text("""
                    INSERT INTO products (store_id, name, slug)
                    VALUES (:store, 'Product', 'shared-slug') RETURNING id
                """),
                {"store": first_store},
            )
            await connection.execute(
                sa.text("""
                    INSERT INTO products (store_id, name, slug)
                    VALUES (:store, 'Product', 'shared-slug')
                """),
                {"store": second_store},
            )
            duplicate = await connection.begin_nested()
            with pytest.raises(IntegrityError):
                await connection.execute(
                    sa.text("""
                        INSERT INTO products (store_id, name, slug)
                        VALUES (:store, 'Duplicate', 'shared-slug')
                    """),
                    {"store": first_store},
                )
            await duplicate.rollback()
            foreign_category = await connection.scalar(
                sa.text("""
                    INSERT INTO categories (store_id, name, slug)
                    VALUES (:store, 'Foreign', 'foreign') RETURNING id
                """),
                {"store": second_store},
            )
            invalid = await connection.begin_nested()
            with pytest.raises(IntegrityError):
                await connection.execute(
                    sa.text("""
                        INSERT INTO product_category_assignments
                            (store_id, product_id, category_id, assigned_by_user_id)
                        VALUES (:store, :product, :category, :actor)
                    """),
                    {
                        "store": first_store,
                        "product": product,
                        "category": foreign_category,
                        "actor": actor,
                    },
                )
            await invalid.rollback()
            assert isinstance(product, UUID)
            assert (
                await connection.scalar(
                    sa.text("SELECT uuid_extract_version(:id)"), {"id": product}
                )
                == 7
            )
    finally:
        await runtime.dispose()


async def test_category_cycles_stale_moves_and_cross_store_parent(session: AsyncSession) -> None:
    store = await add_store(session, "category-tree")
    foreign_store = await add_store(session, "category-tree-foreign")
    user = await add_user(session, "category-tree@example.com")
    service = CatalogService(session)
    own = context(store, user, StoreRole.PRODUCT_MANAGER)
    foreign = context(foreign_store, user, StoreRole.PRODUCT_MANAGER)
    root = await service.create_category(
        context=own, payload=CategoryCreateRequest(name="Root", slug="root")
    )
    child = await service.create_category(
        context=own,
        payload=CategoryCreateRequest(name="Child", slug="child", parent_id=root.id),
    )
    foreign_parent = await service.create_category(
        context=foreign,
        payload=CategoryCreateRequest(name="Foreign", slug="foreign-parent"),
    )
    with pytest.raises(CatalogValidationError, match="unavailable"):
        await service.move_category(
            context=own,
            category_id=child.id,
            payload=CategoryMoveRequest(
                expected_version=child.version, parent_id=foreign_parent.id
            ),
        )
    with pytest.raises(CatalogValidationError, match="descendant"):
        await service.move_category(
            context=own,
            category_id=root.id,
            payload=CategoryMoveRequest(expected_version=root.version, parent_id=child.id),
        )
    moved = await service.move_category(
        context=own,
        category_id=child.id,
        payload=CategoryMoveRequest(expected_version=child.version, sort_position=20),
    )
    with pytest.raises(CatalogConflictError):
        await service.move_category(
            context=own,
            category_id=child.id,
            payload=CategoryMoveRequest(expected_version=moved.version - 1, sort_position=30),
        )
    assert moved.sort_position == 20


async def test_catalog_maximum_name_and_slug_lengths_persist(session: AsyncSession) -> None:
    store = await add_store(session, "catalog-lengths")
    user = await add_user(session, "catalog-lengths@example.com")
    service = CatalogService(session)
    own = context(store, user, StoreRole.PRODUCT_MANAGER)
    rows = [
        await service.create_category(
            context=own,
            payload=CategoryCreateRequest(name="n" * 250, slug="a" * 160),
        ),
        await service.create_collection(
            context=own,
            payload=CollectionCreateRequest(name="n" * 250, slug="b" * 160),
        ),
        await service.create_product(
            context=own,
            payload=ProductCreateRequest(name="n" * 250, slug="c" * 160),
        ),
    ]
    await session.flush()
    for row in rows:
        assert len(row.name) == 250
        assert len(row.slug) == 160


async def test_category_archive_requires_live_children_to_move_or_archive(
    session: AsyncSession,
) -> None:
    store = await add_store(session, "category-archive")
    foreign_store = await add_store(session, "category-archive-foreign")
    user = await add_user(session, "category-archive@example.com")
    service = CatalogService(session)
    own = context(store, user, StoreRole.PRODUCT_MANAGER)
    foreign = context(foreign_store, user, StoreRole.PRODUCT_MANAGER)
    parent = await service.create_category(
        context=own, payload=CategoryCreateRequest(name="Parent", slug="parent")
    )
    active_child = await service.create_category(
        context=own,
        payload=CategoryCreateRequest(
            name="Active child", slug="active-child", parent_id=parent.id
        ),
    )
    active_child = await service.update_category(
        context=own,
        category_id=active_child.id,
        payload=CategoryUpdateRequest(expected_version=active_child.version, status="active"),
    )
    original = (parent.status, parent.archived_at, parent.version, parent.updated_at)

    async def assert_archive_rejected() -> None:
        with pytest.raises(CatalogValidationError, match="Move or archive child categories first"):
            await service.archive_category(
                context=own, category_id=parent.id, expected_version=parent.version
            )
        await session.flush()
        assert (parent.status, parent.archived_at, parent.version, parent.updated_at) == original
        assert (
            await session.scalar(
                sa.select(sa.func.count())
                .select_from(AuditLog)
                .where(AuditLog.subject_id == parent.id, AuditLog.action == "category.archived")
            )
            == 0
        )

    await assert_archive_rejected()
    await service.archive_category(
        context=own, category_id=active_child.id, expected_version=active_child.version
    )
    draft_child = await service.create_category(
        context=own,
        payload=CategoryCreateRequest(name="Draft child", slug="draft-child", parent_id=parent.id),
    )
    await assert_archive_rejected()
    foreign_parent = await service.create_category(
        context=foreign,
        payload=CategoryCreateRequest(name="Foreign parent", slug="foreign-parent"),
    )
    await service.create_category(
        context=foreign,
        payload=CategoryCreateRequest(
            name="Foreign child", slug="foreign-child", parent_id=foreign_parent.id
        ),
    )
    await service.move_category(
        context=own,
        category_id=draft_child.id,
        payload=CategoryMoveRequest(expected_version=draft_child.version, parent_id=None),
    )
    archived_parent = await service.archive_category(
        context=own, category_id=parent.id, expected_version=parent.version
    )
    await session.flush()
    assert archived_parent.status == "archived"
    assert archived_parent.version == original[2] + 1
    assert (
        await session.scalar(
            sa.select(sa.func.count())
            .select_from(AuditLog)
            .where(AuditLog.subject_id == parent.id, AuditLog.action == "category.archived")
        )
        == 1
    )


async def test_assignment_history_versions_activation_and_audit(session: AsyncSession) -> None:
    store = await add_store(session, "catalog-history")
    foreign_store = await add_store(session, "catalog-history-foreign")
    user = await add_user(session, "catalog-history@example.com")
    service = CatalogService(session)
    own = context(store, user, StoreRole.PRODUCT_MANAGER)
    foreign = context(foreign_store, user, StoreRole.PRODUCT_MANAGER)
    category = await service.create_category(
        context=own, payload=CategoryCreateRequest(name="Category", slug="category")
    )
    collection = await service.create_collection(
        context=own,
        payload=CollectionCreateRequest(name="Collection", slug="collection"),
    )
    foreign_category = await service.create_category(
        context=foreign,
        payload=CategoryCreateRequest(name="Foreign", slug="foreign-category"),
    )
    product = await service.create_product(
        context=own, payload=ProductCreateRequest(name="Product", slug="product")
    )
    with pytest.raises(ProductActivationUnavailableError):
        await service.update_product(
            context=own,
            product_id=product.id,
            payload=ProductUpdateRequest(expected_version=product.version, status="active"),
        )
    with pytest.raises(CatalogValidationError, match="unavailable"):
        await service.replace_category_assignments(
            context=own,
            product_id=product.id,
            expected_version=product.version,
            assignments=[AssignmentInput(target_id=foreign_category.id)],
        )
    product, categories = await service.replace_category_assignments(
        context=own,
        product_id=product.id,
        expected_version=product.version,
        assignments=[AssignmentInput(target_id=category.id, sort_position=5)],
    )
    first_assignment_id = categories[0].id
    product, _ = await service.replace_category_assignments(
        context=own,
        product_id=product.id,
        expected_version=product.version,
        assignments=[],
    )
    product, categories = await service.replace_category_assignments(
        context=own,
        product_id=product.id,
        expected_version=product.version,
        assignments=[AssignmentInput(target_id=category.id, sort_position=7)],
    )
    assert categories[0].id != first_assignment_id
    history = (
        await session.scalars(
            sa.select(ProductCategoryAssignment)
            .where(ProductCategoryAssignment.product_id == product.id)
            .order_by(ProductCategoryAssignment.assigned_at, ProductCategoryAssignment.id)
        )
    ).all()
    assert len(history) == 2
    assert sum(row.removed_at is None for row in history) == 1
    duplicate_savepoint = await session.begin_nested()
    session.add(
        ProductCategoryAssignment(
            store_id=store.id,
            product_id=product.id,
            category_id=category.id,
            assigned_by_user_id=user.id,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await duplicate_savepoint.rollback()
    product, collections = await service.replace_collection_assignments(
        context=own,
        product_id=product.id,
        expected_version=product.version,
        assignments=[AssignmentInput(target_id=collection.id)],
    )
    assert collections[0].collection_id == collection.id
    stale_version = product.version - 1
    with pytest.raises(CatalogConflictError):
        await service.update_product(
            context=own,
            product_id=product.id,
            payload=ProductUpdateRequest(expected_version=stale_version, name="Stale"),
        )
    await session.flush()
    actions = set(
        await session.scalars(
            sa.select(AuditLog.action).where(
                AuditLog.store_id == store.id,
                AuditLog.subject_id.in_([category.id, collection.id, product.id]),
            )
        )
    )
    assert {
        "category.created",
        "collection.created",
        "product.created",
        "product.categories_changed",
        "product.collections_changed",
    } <= actions


async def test_permissions_current_state_and_platform_audit(session: AsyncSession) -> None:
    store = await add_store(session, "catalog-auth")
    manager = await add_user(session, "catalog-manager@example.com")
    inventory = await add_user(session, "catalog-inventory@example.com")
    viewer = await add_user(session, "catalog-viewer@example.com")
    platform = await add_user(session, "catalog-platform@example.com")
    manager_membership = StoreMembership(
        store_id=store.id, user_id=manager.id, role=StoreRole.PRODUCT_MANAGER.value
    )
    session.add_all(
        [
            manager_membership,
            StoreMembership(
                store_id=store.id,
                user_id=inventory.id,
                role=StoreRole.INVENTORY_MANAGER.value,
            ),
            StoreMembership(store_id=store.id, user_id=viewer.id, role=StoreRole.VIEWER.value),
            PlatformRoleAssignment(user_id=platform.id, role="platform_super_admin"),
        ]
    )
    await session.flush()
    authorization = AuthorizationService(session)
    manager_context = await authorization.authorize_store_access(
        principal=VerifiedPrincipal(user_id=manager.id),
        store_id=store.id,
        permission=Permission.PRODUCT_MANAGE,
    )
    product = await CatalogService(session).create_product(
        context=manager_context,
        payload=ProductCreateRequest(name="Authorized", slug="authorized"),
    )
    for denied_user in (inventory, viewer):
        with pytest.raises(AccessDeniedError):
            await authorization.authorize_store_access(
                principal=VerifiedPrincipal(user_id=denied_user.id),
                store_id=store.id,
                permission=Permission.PRODUCT_MANAGE,
            )
    manager_membership.status = "revoked"
    manager_membership.revoked_at = datetime.now(UTC)
    manager_membership.revoked_by_user_id = manager.id
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=VerifiedPrincipal(user_id=manager.id),
            store_id=store.id,
            permission=Permission.PRODUCT_READ,
        )
    store.status = "suspended"
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=VerifiedPrincipal(user_id=platform.id),
            store_id=store.id,
            permission=Permission.PRODUCT_MANAGE,
        )
    store.status = "active"
    await session.flush()
    platform_context = await authorization.authorize_store_access(
        principal=VerifiedPrincipal(user_id=platform.id),
        store_id=store.id,
        permission=Permission.PRODUCT_MANAGE,
    )
    await CatalogService(session).update_product(
        context=platform_context,
        product_id=product.id,
        payload=ProductUpdateRequest(expected_version=product.version, name="Platform edit"),
    )
    await session.flush()
    event = await session.scalar(
        sa.select(AuditLog).where(
            AuditLog.action == "product.updated", AuditLog.subject_id == product.id
        )
    )
    assert event is not None
    assert event.authorization_scope == "platform"
    assert event.actor_user_id == platform.id


def test_preflight_requires_explicit_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHASE3C_DISPOSABLE_TEST_OPT_IN", raising=False)
    with pytest.raises(RuntimeError, match="opt-in"):
        asyncio.run(preflight_disposable_database())
