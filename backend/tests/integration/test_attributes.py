"""Phase 3E checks for a newly provisioned, disposable PostgreSQL 18 database."""

import asyncio
import io
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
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
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import ForeignKeyConstraint

from app import models  # noqa: F401 -- register metadata
from app.core.config import get_settings, validate_database_url
from app.database.base import Base
from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.audit_log import AuditLog
from app.models.category import Category
from app.models.product import Product
from app.models.store import Store
from app.models.user import User
from app.schemas.attributes import (
    AttributeCreateRequest,
    ChoiceCreateRequest,
    ProductAttributeInput,
    ReplaceProductAttributesRequest,
    ReplaceTemplateRequest,
    TemplateAssignmentInput,
)
from app.schemas.catalog import AssignmentInput, ProductCreateRequest
from app.schemas.media import GalleryItemInput, ReplaceProductGalleryRequest
from app.schemas.pricing import ReadinessBlockerCode, VariantPriceCreateRequest
from app.schemas.variants import VariantCreateRequest
from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, StoreRole
from app.services.attributes import AttributeService
from app.services.catalog import CatalogService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.currency_settings import CurrencySettingsService
from app.services.media import MediaService
from app.services.pricing import PricingService
from app.services.readiness import ReadinessBlockedError, ReadinessService
from app.services.variants import VariantService

MIGRATION_URL = os.getenv("PHASE3E_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE3E_RUNTIME_DATABASE_URL", "")
AUTH_URL = os.getenv("PHASE3E_AUTH_DATABASE_URL", "")
EXPECTED_DATABASE = os.getenv("PHASE3E_EXPECTED_DATABASE", "")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not all((MIGRATION_URL, RUNTIME_URL, AUTH_URL)),
    reason="requires a new disposable Phase 3E PostgreSQL 18 database",
)


async def _preflight() -> None:
    if os.getenv("PHASE3E_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Phase 3E disposable-test opt-in is required")
    if not EXPECTED_DATABASE.startswith("phase3e_test_"):
        raise RuntimeError("Use a newly named phase3e_test_ database")
    urls = (MIGRATION_URL, RUNTIME_URL, AUTH_URL)
    for url, role in zip(
        urls, ("commerce_migration", "commerce_runtime", "commerce_auth"), strict=True
    ):
        validate_database_url("Phase 3E test URL", url, role, False)
        if make_url(url).database != EXPECTED_DATABASE:
            raise RuntimeError("Unexpected Phase 3E database")
    if len({(make_url(url).host, make_url(url).port) for url in urls}) != 1:
        raise RuntimeError("Migration and runtime URLs target different hosts")
    identities = []
    for url in urls:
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
                    SELECT EXISTS (
                        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','f','S')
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
    if identities[0] != identities[1]:
        raise RuntimeError("Database identities differ")


async def _remove_empty_alembic_marker() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.begin() as connection:
            version = await connection.scalar(sa.text("SELECT version_num FROM alembic_version"))
            if version is not None:
                raise RuntimeError("Downgrade did not reach base")
            await connection.execute(sa.text("DROP TABLE alembic_version"))
    finally:
        await engine.dispose()


async def _legacy_table_state() -> list[tuple[str, str, str | None]]:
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
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'S')
                  AND c.relname NOT IN (
                      'attribute_definitions', 'attribute_choices',
                      'category_attribute_assignments', 'product_attribute_values',
                      'product_descriptions', 'media_assets',
                      'product_media_assignments', 'variant_media_assignments',
                      'promotions', 'promotion_scope_assignments',
                      'storefront_configuration_revisions',
                      'storefront_configurations',
                      'storefront_revision_references',
                      'carts', 'cart_items', 'cart_events',
                      'cart_idempotency_records'
                  )
                  AND c.relname NOT LIKE 'inventory_%'
                ORDER BY c.relname
            """)
            )
            return [tuple(row) for row in rows]
    finally:
        await engine.dispose()


async def _phase3e_tables_absent() -> bool:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            return not bool(
                await connection.scalar(
                    sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_tables WHERE schemaname = 'public'
                      AND tablename IN (
                          'attribute_definitions', 'attribute_choices',
                          'category_attribute_assignments', 'product_attribute_values',
                          'product_descriptions'
                      )
                )
            """)
                )
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def migrated_database() -> Iterator[None]:
    asyncio.run(_preflight())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        get_settings.cache_clear()
        config = Config(str(BACKEND / "alembic.ini"))
        command.upgrade(config, "head")
        legacy_state = asyncio.run(_legacy_table_state())
        command.downgrade(config, "0010")
        assert asyncio.run(_phase3e_tables_absent())
        assert asyncio.run(_legacy_table_state()) == legacy_state
        command.upgrade(config, "head")
        assert asyncio.run(_legacy_table_state()) == legacy_state
        try:
            yield
        finally:
            command.downgrade(config, "base")
            asyncio.run(_remove_empty_alembic_marker())
            get_settings.cache_clear()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as database_session:
        yield database_session
    await engine.dispose()


def _context(store: Store, user: User, *, platform: bool = False) -> StoreAccessContext:
    return StoreAccessContext(
        store_id=store.id,
        principal_user_id=user.id,
        role=None if platform else StoreRole.PRODUCT_MANAGER,
        permissions=frozenset(
            ROLE_PERMISSIONS[StoreRole.STORE_OWNER]
            if platform
            else ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]
        ),
        authorization_scope="platform" if platform else "store",
    )


async def test_attribute_lifecycle_template_values_and_description(session: AsyncSession) -> None:
    store = Store(name="Phase 3E Store", slug="phase3e-store")
    foreign = Store(name="Phase 3E Foreign", slug="phase3e-foreign")
    actor = User(email="phase3e@example.com")
    session.add_all([store, foreign, actor])
    await session.flush()
    context = _context(store, actor, platform=True)
    catalog = CatalogService(session)
    attributes = AttributeService(session)
    category = Category(store_id=store.id, name="Earbuds", slug="earbuds")
    second_category = Category(store_id=store.id, name="Wireless", slug="wireless")
    product = Product(store_id=store.id, name="Earbuds", slug="earbuds")
    session.add_all([category, second_category, product])
    await session.flush()
    empty_description = await attributes.update_description(
        context, product.id, product.version, {"type": "doc", "content": []}
    )
    assert empty_description.product_version == product.version
    await catalog.replace_category_assignments(
        context=context,
        product_id=product.id,
        expected_version=product.version,
        assignments=[
            AssignmentInput(target_id=category.id, sort_position=0),
            AssignmentInput(target_id=second_category.id, sort_position=1),
        ],
    )
    definition = await attributes.create_definition(
        context,
        AttributeCreateRequest(code="Connectivity", name="Connectivity", data_type="single_choice"),
    )
    assert definition.code == "connectivity"
    assert definition.id.version == 7
    foreign_definition = await attributes.create_definition(
        _context(foreign, actor),
        AttributeCreateRequest(code="connectivity", name="Connectivity", data_type="short_text"),
    )
    assert foreign_definition.code == definition.code
    with pytest.raises(CatalogNotFoundError):
        await attributes.get_definition(_context(foreign, actor), definition.id)
    choice = await attributes.create_choice(
        context, definition.id, ChoiceCreateRequest(code="Bluetooth", label="Bluetooth")
    )
    template_version, assignments = await attributes.replace_template(
        context,
        category.id,
        ReplaceTemplateRequest(
            expected_version=category.version,
            assignments=[
                TemplateAssignmentInput(
                    attribute_definition_id=definition.id,
                    required=True,
                    display_group="Technical",
                )
            ],
        ),
    )
    assert template_version == category.version and len(assignments) == 1
    with pytest.raises(CatalogConflictError):
        await attributes.replace_template(
            context,
            category.id,
            ReplaceTemplateRequest(expected_version=template_version - 1, assignments=[]),
        )
    with pytest.raises(CatalogNotFoundError):
        await attributes.replace_template(
            _context(foreign, actor),
            category.id,
            ReplaceTemplateRequest(expected_version=category.version, assignments=[]),
        )
    await attributes.replace_template(
        context,
        second_category.id,
        ReplaceTemplateRequest(
            expected_version=second_category.version,
            assignments=[
                TemplateAssignmentInput(
                    attribute_definition_id=definition.id,
                    filterable=True,
                    searchable=True,
                    comparable=True,
                    display_group="Other",
                )
            ],
        ),
    )
    resolved = await attributes.resolved_attributes(context, product.id)
    assert len(resolved) == 1
    assert resolved[0].required and resolved[0].filterable and resolved[0].searchable
    assert resolved[0].comparable and resolved[0].display_group == "Technical"
    assert len((await attributes.category_template(context, category.id))[1]) == 1
    readiness = await ReadinessService(session).product_readiness(
        context=context, product_id=product.id
    )
    assert ReadinessBlockerCode.REQUIRED_ATTRIBUTES_MISSING in {
        blocker.code for blocker in readiness.blockers
    }
    await session.flush()
    before_rejection = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    with pytest.raises(ReadinessBlockedError) as blocked:
        await ReadinessService(session).activate_product(
            context=context, product_id=product.id, expected_version=product.version
        )
    assert ReadinessBlockerCode.REQUIRED_ATTRIBUTES_MISSING in {
        blocker.code for blocker in blocked.value.readiness.blockers
    }
    assert product.status == "draft"
    assert (
        await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == before_rejection
    )
    with pytest.raises(CatalogValidationError):
        await attributes.replace_product_values(
            context,
            product.id,
            ReplaceProductAttributesRequest(expected_version=product.version, values=[]),
        )
    payload = ReplaceProductAttributesRequest(
        expected_version=product.version,
        values=[ProductAttributeInput(attribute_definition_id=definition.id, choice_id=choice.id)],
    )
    with pytest.raises(CatalogNotFoundError):
        await attributes.replace_product_values(_context(foreign, actor), product.id, payload)
    version, values = await attributes.replace_product_values(context, product.id, payload)
    assert version == product.version and values[0].choice_id == choice.id
    readiness = await ReadinessService(session).product_readiness(
        context=context, product_id=product.id
    )
    assert ReadinessBlockerCode.REQUIRED_ATTRIBUTES_MISSING not in {
        blocker.code for blocker in readiness.blockers
    }
    await session.flush()
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    same_version, same_values = await attributes.replace_product_values(
        context,
        product.id,
        ReplaceProductAttributesRequest(expected_version=version, values=payload.values),
    )
    assert same_version == version and len(same_values) == 1
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    with pytest.raises(CatalogConflictError):
        await attributes.replace_product_values(context, product.id, payload)
    document = {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Wireless"}]}],
    }
    description = await attributes.update_description(
        context, product.id, product.version, document
    )
    assert description.plain_text == "Wireless"
    with pytest.raises(CatalogConflictError):
        await attributes.update_description(
            context, product.id, description.product_version - 1, document
        )
    with pytest.raises(CatalogNotFoundError):
        await attributes.description(_context(foreign, actor), product.id)
    with pytest.raises(CatalogValidationError):
        await attributes.update_description(
            context,
            product.id,
            description.product_version,
            {"type": "doc", "content": [{"type": "script", "text": "private"}]},
        )
    assert product.version == description.product_version
    await session.flush()
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    again = await attributes.update_description(
        context, product.id, description.product_version, document
    )
    assert again.product_version == description.product_version
    await session.flush()
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    assert product.description == "Wireless"


@pytest.mark.parametrize("data_type", ["single_choice", "multiple_choice"])
async def test_archived_selected_choice_blocks_activation_and_identical_replacement(
    session: AsyncSession, data_type: Literal["single_choice", "multiple_choice"]
) -> None:
    suffix = uuid4().hex[:12]
    store = Store(name="Choice Readiness Store", slug=f"choice-readiness-{suffix}")
    actor = User(email=f"choice-readiness-{suffix}@example.com")
    session.add_all([store, actor])
    await session.flush()
    context = _context(store, actor, platform=True)
    catalog = CatalogService(session)
    attributes = AttributeService(session)
    readiness_service = ReadinessService(session)
    category = Category(store_id=store.id, name="Choice Readiness", slug="choice-readiness")
    session.add(category)
    await session.flush()
    product = await catalog.create_product(
        context=context,
        payload=ProductCreateRequest(name="Choice Product", slug="choice-product"),
    )
    variant = await VariantService(session).create_variant(
        context=context,
        product_id=product.id,
        payload=VariantCreateRequest(
            expected_product_version=product.version, sku=f"CHOICE-{suffix}", selections=[]
        ),
    )
    await catalog.replace_category_assignments(
        context=context,
        product_id=product.id,
        expected_version=product.version,
        assignments=[AssignmentInput(target_id=category.id, sort_position=0)],
    )
    definition = await attributes.create_definition(
        context,
        AttributeCreateRequest(code="selection", name="Selection", data_type=data_type),
    )
    first = await attributes.create_choice(
        context, definition.id, ChoiceCreateRequest(code="first", label="First")
    )
    selected_ids = [first.id]
    if data_type == "multiple_choice":
        second = await attributes.create_choice(
            context, definition.id, ChoiceCreateRequest(code="second", label="Second")
        )
        selected_ids.append(second.id)
    await attributes.replace_template(
        context,
        category.id,
        ReplaceTemplateRequest(
            expected_version=category.version,
            assignments=[
                TemplateAssignmentInput(attribute_definition_id=definition.id, required=True)
            ],
        ),
    )
    input_value = (
        ProductAttributeInput(attribute_definition_id=definition.id, choice_id=first.id)
        if data_type == "single_choice"
        else ProductAttributeInput(attribute_definition_id=definition.id, choice_ids=selected_ids)
    )
    _, saved_values = await attributes.replace_product_values(
        context,
        product.id,
        ReplaceProductAttributesRequest(expected_version=product.version, values=[input_value]),
    )
    assert len(saved_values) == len(selected_ids)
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
    await readiness_service.activate_variant(
        context=context,
        product_id=product.id,
        variant_id=variant.id,
        expected_product_version=product.version,
        expected_variant_version=variant.version,
    )
    image = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(image, format="PNG")
    media = MediaService(session)
    asset = await media.upload(
        context, filename="choice.png", content_type="image/png", content=image.getvalue()
    )
    await media.replace_product_gallery(
        context,
        product.id,
        ReplaceProductGalleryRequest(
            expected_version=product.version,
            primary_asset_id=asset.id,
            items=[GalleryItemInput(asset_id=asset.id, alt_text="Choice product")],
        ),
    )
    assert (await readiness_service.product_readiness(context=context, product_id=product.id)).ready
    await attributes.change_choice(context, definition.id, first.id, None, first.version)
    await session.flush()
    product_version = product.version
    variant_status = variant.status
    variant_version = variant.version
    value_snapshot = [
        (value.id, value.choice_id, value.sort_position, value.removed_at) for value in saved_values
    ]
    audit_count = await session.scalar(sa.select(sa.func.count()).select_from(AuditLog))

    readiness = await readiness_service.product_readiness(context=context, product_id=product.id)
    assert not readiness.ready
    assert ReadinessBlockerCode.ATTRIBUTE_VALUE_UNAVAILABLE in {
        blocker.code for blocker in readiness.blockers
    }
    assert ReadinessBlockerCode.REQUIRED_ATTRIBUTES_MISSING not in {
        blocker.code for blocker in readiness.blockers
    }
    with pytest.raises(ReadinessBlockedError) as blocked:
        await readiness_service.activate_product(
            context=context, product_id=product.id, expected_version=product_version
        )
    assert ReadinessBlockerCode.ATTRIBUTE_VALUE_UNAVAILABLE in {
        blocker.code for blocker in blocked.value.readiness.blockers
    }
    with pytest.raises(CatalogValidationError, match="Archived choices"):
        await attributes.replace_product_values(
            context,
            product.id,
            ReplaceProductAttributesRequest(expected_version=product_version, values=[input_value]),
        )
    await session.flush()
    assert product.status == "draft" and product.version == product_version
    assert variant.status == variant_status and variant.version == variant_version
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count
    assert [
        (value.id, value.choice_id, value.sort_position, value.removed_at)
        for value in await attributes.repo.values(context.store_id, product.id)
    ] == value_snapshot
    # Simulate an out-of-band definition archive while the historical value remains.
    archived_at = datetime.now(UTC)
    definition.status = "archived"
    definition.archived_at = archived_at
    definition.updated_at = archived_at
    definition.version += 1
    await session.flush()
    with pytest.raises(CatalogValidationError, match="Archived attributes"):
        await attributes.replace_product_values(
            context,
            product.id,
            ReplaceProductAttributesRequest(expected_version=product_version, values=[input_value]),
        )
    assert product.version == product_version
    assert await session.scalar(sa.select(sa.func.count()).select_from(AuditLog)) == audit_count


async def test_schema_grants_and_metadata() -> None:
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:

            def compare(sync_connection: sa.Connection) -> list:
                context = MigrationContext.configure(
                    sync_connection, opts={"compare_type": True, "compare_server_default": True}
                )
                return compare_metadata(context, Base.metadata)

            assert await connection.run_sync(compare) == []
            tables = (
                "attribute_definitions",
                "attribute_choices",
                "category_attribute_assignments",
                "product_attribute_values",
                "product_descriptions",
            )
            updates = (
                await connection.execute(
                    sa.text("""
                    SELECT table_name, column_name
                    FROM information_schema.column_privileges
                    WHERE grantee = 'commerce_runtime'
                      AND table_schema = 'public'
                      AND privilege_type = 'UPDATE'
                      AND table_name IN (
                          'attribute_definitions', 'attribute_choices',
                          'category_attribute_assignments', 'product_attribute_values',
                          'product_descriptions'
                      )
                """)
                )
            ).all()
            assert set(updates) == {
                (table, column)
                for table, columns in {
                    "attribute_definitions": (
                        "name",
                        "help_text",
                        "status",
                        "version",
                        "updated_at",
                        "archived_at",
                    ),
                    "attribute_choices": (
                        "label",
                        "sort_position",
                        "status",
                        "version",
                        "updated_at",
                        "archived_at",
                    ),
                    "category_attribute_assignments": ("removed_at",),
                    "product_attribute_values": ("removed_at",),
                    "product_descriptions": (
                        "document",
                        "plain_text",
                        "updated_at",
                    ),
                }.items()
                for column in columns
            }
            for table in tables:
                assert await connection.scalar(
                    sa.text(
                        "SELECT has_table_privilege('commerce_runtime', :table, 'SELECT') "
                        "AND has_table_privilege('commerce_runtime', :table, 'INSERT') "
                        "AND NOT has_table_privilege('commerce_runtime', :table, 'DELETE') "
                        "AND NOT has_table_privilege('commerce_runtime', :table, 'TRUNCATE') "
                        "AND NOT has_table_privilege('commerce_auth', :table, 'SELECT')"
                    ),
                    {"table": table},
                )
                assert not await connection.scalar(
                    sa.text(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.role_table_grants "
                        "WHERE grantee = 'commerce_auth' AND table_name = :table)"
                    ),
                    {"table": table},
                )
                assert await connection.scalar(
                    sa.text(
                        "SELECT relowner = 'commerce_migration'::regrole "
                        "FROM pg_class WHERE relname = :table"
                    ),
                    {"table": table},
                )
    finally:
        await engine.dispose()


async def test_phase3e_constraints_indexes_and_exact_direct_privileges() -> None:
    mapped = (
        AttributeDefinition,
        AttributeChoice,
        CategoryAttributeAssignment,
        ProductAttributeValue,
        ProductDescription,
    )
    engine = create_async_engine(MIGRATION_URL)
    try:
        async with engine.connect() as connection:
            for model in mapped:
                table = model.__table__
                assert isinstance(table, sa.Table)
                constraints = (
                    await connection.execute(
                        sa.text("""
                            SELECT conname, contype::text AS contype, pg_get_constraintdef(oid)
                            FROM pg_constraint
                            WHERE conrelid = to_regclass(:table) AND contype <> 'n'
                        """),
                        {"table": table.name},
                    )
                ).all()
                assert {row.conname for row in constraints} == {
                    item.name for item in table.constraints
                }
                assert all(row.contype in {"p", "u", "c", "f"} for row in constraints)
                for constraint in table.constraints:
                    if isinstance(constraint, ForeignKeyConstraint):
                        actual = next(row for row in constraints if row.conname == constraint.name)
                        assert actual.contype == "f"
                        for element in constraint.elements:
                            assert element.parent.name in actual.pg_get_constraintdef
                            assert element.column.name in actual.pg_get_constraintdef
                        assert "ON DELETE RESTRICT" in actual.pg_get_constraintdef
                indexes = (
                    await connection.execute(
                        sa.text("""
                            SELECT indexname, indexdef FROM pg_indexes
                            WHERE schemaname = 'public' AND tablename = :table
                        """),
                        {"table": table.name},
                    )
                ).all()
                expected_indexes = {item.name for item in table.indexes}
                assert {row.indexname for row in indexes} == expected_indexes | {
                    row.conname for row in constraints if row.contype in {"p", "u"}
                }
                for index in table.indexes:
                    actual = next(row for row in indexes if row.indexname == index.name)
                    assert ("CREATE UNIQUE INDEX" in actual.indexdef) == index.unique
                    predicate = index.dialect_options["postgresql"].get("where")
                    if predicate is not None:
                        assert " WHERE " in actual.indexdef

            direct = (
                await connection.execute(
                    sa.text("""
                    SELECT c.relname, COALESCE(r.rolname, 'PUBLIC') AS grantee,
                           a.privilege_type
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    CROSS JOIN LATERAL aclexplode(c.relacl) a
                    LEFT JOIN pg_roles r ON r.oid = a.grantee
                    WHERE n.nspname = 'public'
                      AND c.relname = ANY(:tables)
                      AND c.relkind = 'r'
                """),
                    {"tables": [model.__tablename__ for model in mapped]},
                )
            ).all()
            runtime_direct = {
                (row.relname, row.privilege_type)
                for row in direct
                if row.grantee == "commerce_runtime"
            }
            assert runtime_direct == {
                (model.__tablename__, privilege)
                for model in mapped
                for privilege in ("SELECT", "INSERT")
            }
            assert not any(row.grantee in {"commerce_auth", "PUBLIC"} for row in direct)
            for model in mapped:
                table = model.__tablename__
                for privilege in (
                    "SELECT",
                    "INSERT",
                    "UPDATE",
                    "DELETE",
                    "TRUNCATE",
                    "REFERENCES",
                    "TRIGGER",
                ):
                    allowed = await connection.scalar(
                        sa.text(
                            "SELECT has_table_privilege('commerce_runtime', :table, :privilege)"
                        ),
                        {"table": table, "privilege": privilege},
                    )
                    assert allowed is (privilege in {"SELECT", "INSERT"})
                    assert not await connection.scalar(
                        sa.text("SELECT has_table_privilege('commerce_auth', :table, :privilege)"),
                        {"table": table, "privilege": privilege},
                    )
            assert not await connection.scalar(
                sa.text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'S'
                )
            """)
            )
    finally:
        await engine.dispose()


async def test_database_rejects_cross_store_types_choices_and_oversize_jsonb(
    session: AsyncSession,
) -> None:
    store = Store(name="Constraint Store", slug="phase3e-constraint-store")
    foreign = Store(name="Other Constraint Store", slug="phase3e-other-constraint-store")
    actor = User(email="phase3e-constraints@example.com")
    session.add_all([store, foreign, actor])
    await session.flush()
    context = _context(store, actor)
    attributes = AttributeService(session)
    number = await attributes.create_definition(
        context, AttributeCreateRequest(code="count", name="Count", data_type="integer")
    )
    short_text = await attributes.create_definition(
        context,
        AttributeCreateRequest(code="short-note", name="Short note", data_type="short_text"),
    )
    long_text = await attributes.create_definition(
        context, AttributeCreateRequest(code="long-note", name="Long note", data_type="long_text")
    )
    choice_definition = await attributes.create_definition(
        context, AttributeCreateRequest(code="color", name="Color", data_type="single_choice")
    )
    choice = await attributes.create_choice(
        context, choice_definition.id, ChoiceCreateRequest(code="red", label="Red")
    )
    product = Product(store_id=store.id, name="Constraint Product", slug="constraint-product")
    session.add(product)
    await session.flush()

    async def rejects(statement: str, params: dict, constraint: str | None = None) -> None:
        with pytest.raises(IntegrityError) as error:
            async with session.begin_nested():
                await session.execute(sa.text(statement), params)
                await session.flush()
        if constraint is not None:
            assert constraint in str(error.value)

    await rejects(
        """INSERT INTO attribute_definitions
           (store_id, code, name, data_type, created_by_user_id)
           VALUES (:store_id, 'count', 'Duplicate', 'integer', :actor_id)""",
        {"store_id": store.id, "actor_id": actor.id},
    )
    await rejects(
        """INSERT INTO attribute_definitions
           (store_id, code, name, data_type, unit_code, created_by_user_id)
           VALUES (:store_id, 'unit-invalid', 'Invalid unit', 'boolean', 'kg', :actor_id)""",
        {"store_id": store.id, "actor_id": actor.id},
    )
    await rejects(
        """INSERT INTO attribute_choices
           (store_id, attribute_definition_id, choice_type, code, label)
           VALUES (:store_id, :definition_id, 'single_choice', 'invalid', 'Invalid')""",
        {"store_id": foreign.id, "definition_id": choice_definition.id},
    )
    await rejects(
        """INSERT INTO product_attribute_values
           (store_id, product_id, attribute_definition_id, value_type, integer_value)
           VALUES (:store_id, :product_id, :definition_id, 'integer', 1)""",
        {"store_id": foreign.id, "product_id": product.id, "definition_id": number.id},
    )
    await rejects(
        """INSERT INTO product_attribute_values
           (store_id, product_id, attribute_definition_id, value_type, integer_value)
           VALUES (:store_id, :product_id, :definition_id, 'integer', 1)""",
        {"store_id": store.id, "product_id": product.id, "definition_id": choice_definition.id},
    )
    await rejects(
        """INSERT INTO product_attribute_values
           (store_id, product_id, attribute_definition_id, value_type, integer_value,
            boolean_value)
           VALUES (:store_id, :product_id, :definition_id, 'integer', 1, true)""",
        {"store_id": store.id, "product_id": product.id, "definition_id": number.id},
    )
    await rejects(
        """INSERT INTO product_attribute_values
           (store_id, product_id, attribute_definition_id, value_type, integer_value,
            assigned_at, removed_at)
           VALUES (:store_id, :product_id, :definition_id, 'integer', 1,
                   '2026-01-02T00:00:00Z'::timestamptz,
                   '2026-01-01T00:00:00Z'::timestamptz)""",
        {"store_id": store.id, "product_id": product.id, "definition_id": number.id},
        "ck_product_attribute_values_removal_after_assignment",
    )
    for definition, value_type, column, constraint in (
        (
            short_text,
            "short_text",
            "short_text_value",
            "ck_product_attribute_values_short_text_nonempty",
        ),
        (
            long_text,
            "long_text",
            "long_text_value",
            "ck_product_attribute_values_long_text_nonempty",
        ),
    ):
        await rejects(
            f"""INSERT INTO product_attribute_values
               (store_id, product_id, attribute_definition_id, value_type, {column})
               VALUES (:store_id, :product_id, :definition_id, :value_type, '')""",
            {
                "store_id": store.id,
                "product_id": product.id,
                "definition_id": definition.id,
                "value_type": value_type,
            },
            constraint,
        )
    await rejects(
        """INSERT INTO product_attribute_values
           (store_id, product_id, attribute_definition_id, value_type, choice_id)
           VALUES (:store_id, :product_id, :definition_id, 'single_choice', :choice_id)""",
        {
            "store_id": store.id,
            "product_id": product.id,
            "definition_id": number.id,
            "choice_id": choice.id,
        },
    )
    await rejects(
        """INSERT INTO product_descriptions
           (store_id, product_id, document, schema_version, plain_text)
           VALUES (:store_id, :product_id, CAST(:document AS JSONB), 1, '')""",
        {
            "store_id": store.id,
            "product_id": product.id,
            "document": '{"type":"doc","content":[{"type":"text","text":"' + "x" * 66000 + '"}]}',
        },
    )
    await rejects(
        """INSERT INTO product_descriptions
           (store_id, product_id, document, schema_version, plain_text)
           VALUES (:store_id, :product_id, CAST(:document AS JSONB), 1, '')""",
        {
            "store_id": foreign.id,
            "product_id": product.id,
            "document": '{"type":"doc","content":[]}',
        },
    )


async def test_runtime_and_auth_roles_cannot_delete_or_read_description() -> None:
    for url, statement in (
        (RUNTIME_URL, "DELETE FROM product_descriptions"),
        (RUNTIME_URL, "TRUNCATE product_attribute_values"),
    ):
        engine = create_async_engine(url)
        try:
            with pytest.raises(DBAPIError):
                async with engine.begin() as connection:
                    await connection.execute(sa.text(statement))
        finally:
            await engine.dispose()
    engine = create_async_engine(AUTH_URL)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(sa.text("SELECT document FROM product_descriptions"))
    finally:
        await engine.dispose()


async def test_concurrent_replacements_serialize_and_keep_one_current_value() -> None:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        suffix = uuid4().hex[:12]
        async with factory.begin() as setup:
            store = Store(name="Concurrent Store", slug=f"phase3e-concurrent-{suffix}")
            actor = User(email=f"phase3e-concurrent-{suffix}@example.com")
            setup.add_all([store, actor])
            await setup.flush()
            category = Category(store_id=store.id, name="Concurrent", slug="concurrent")
            product = Product(store_id=store.id, name="Concurrent", slug="concurrent")
            setup.add_all([category, product])
            await setup.flush()
            context = _context(store, actor)
            definition = await AttributeService(setup).create_definition(
                context,
                AttributeCreateRequest(
                    code="concurrent-note", name="Concurrent note", data_type="short_text"
                ),
            )
            await CatalogService(setup).replace_category_assignments(
                context=context,
                product_id=product.id,
                expected_version=product.version,
                assignments=[AssignmentInput(target_id=category.id, sort_position=0)],
            )
            await AttributeService(setup).replace_template(
                context,
                category.id,
                ReplaceTemplateRequest(
                    expected_version=category.version,
                    assignments=[TemplateAssignmentInput(attribute_definition_id=definition.id)],
                ),
            )
            await setup.flush()
            expected_version = product.version
            before_audits = await setup.scalar(sa.select(sa.func.count()).select_from(AuditLog))
            assert before_audits is not None
            product_id = product.id
            definition_id = definition.id
            store_id = store.id
            actor_id = actor.id

        async def replace(value: str) -> tuple[int, list[ProductAttributeValue]]:
            async with factory.begin() as writer:
                writer_context = StoreAccessContext(
                    store_id=store_id,
                    principal_user_id=actor_id,
                    role=StoreRole.PRODUCT_MANAGER,
                    permissions=frozenset(ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]),
                    authorization_scope="store",
                )
                return await AttributeService(writer).replace_product_values(
                    writer_context,
                    product_id,
                    ReplaceProductAttributesRequest(
                        expected_version=expected_version,
                        values=[
                            ProductAttributeInput(
                                attribute_definition_id=definition_id, short_text_value=value
                            )
                        ],
                    ),
                )

        outcomes = await asyncio.gather(replace("first"), replace("second"), return_exceptions=True)
        assert sum(isinstance(item, CatalogConflictError) for item in outcomes) == 1
        assert sum(isinstance(item, tuple) for item in outcomes) == 1
        async with factory.begin() as verify:
            saved_product = await verify.get(Product, product_id)
            assert saved_product is not None and saved_product.version == expected_version + 1
            values = await AttributeService(verify).product_values(context, product_id)
            assert len(values[1]) == 1
            assert values[1][0].short_text_value in {"first", "second"}
            after_audits = await verify.scalar(sa.select(sa.func.count()).select_from(AuditLog))
            assert after_audits == before_audits + 1
    finally:
        await engine.dispose()
