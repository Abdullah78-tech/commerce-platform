from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attributes import ProductDescription
from app.models.category import Category
from app.models.collection import Collection
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.repositories.attributes import AttributeRepository
from app.repositories.catalog import CatalogRepository
from app.repositories.variants import VariantRepository
from app.schemas.catalog import (
    AssignmentInput,
    CategoryCreateRequest,
    CategoryMoveRequest,
    CategoryUpdateRequest,
    CollectionCreateRequest,
    CollectionUpdateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
    ProductActivationUnavailableError,
)
from app.services.description_document import legacy_document


def _now() -> datetime:
    return datetime.now(UTC)


class CatalogService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = CatalogRepository(session)
        self._variants = VariantRepository(session)
        self._audit = AuditService(session)
        self._attributes = AttributeRepository(session)

    async def _lock_store(self, context: StoreAccessContext) -> None:
        if not await self._repository.lock_active_store(context=context):
            raise CatalogNotFoundError

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    async def list_categories(
        self,
        *,
        context: StoreAccessContext,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[Category]:
        context.require(Permission.PRODUCT_READ)
        return await self._repository.list_categories(context=context, limit=limit, cursor=cursor)

    async def get_category(self, *, context: StoreAccessContext, category_id: UUID) -> Category:
        context.require(Permission.PRODUCT_READ)
        category = await self._repository.get_category(context=context, category_id=category_id)
        if category is None:
            raise CatalogNotFoundError
        return category

    async def create_category(
        self, *, context: StoreAccessContext, payload: CategoryCreateRequest
    ) -> Category:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        if payload.parent_id is not None:
            parent = await self._repository.get_category(
                context=context, category_id=payload.parent_id
            )
            if parent is None or parent.status == "archived":
                raise CatalogValidationError("Parent category is unavailable")
        category = Category(
            store_id=context.store_id,
            parent_id=payload.parent_id,
            name=payload.name,
            slug=payload.slug,
            status="draft",
            sort_position=payload.sort_position,
        )
        self._repository.add(category)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="category.created",
            subject_type="category",
            subject_id=category.id,
        )
        return category

    async def update_category(
        self,
        *,
        context: StoreAccessContext,
        category_id: UUID,
        payload: CategoryUpdateRequest,
    ) -> Category:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        category = await self._repository.get_category(
            context=context, category_id=category_id, for_update=True
        )
        self._check_version(category, payload.expected_version)
        assert category is not None
        if category.status == "archived":
            raise CatalogValidationError("Archived categories cannot be updated")
        for field in payload.model_fields_set - {"expected_version"}:
            setattr(category, field, getattr(payload, field))
        category.version += 1
        category.updated_at = _now()
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="category.updated",
            subject_type="category",
            subject_id=category.id,
        )
        return category

    async def move_category(
        self,
        *,
        context: StoreAccessContext,
        category_id: UUID,
        payload: CategoryMoveRequest,
    ) -> Category:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        category = await self._repository.get_category(
            context=context, category_id=category_id, for_update=True
        )
        self._check_version(category, payload.expected_version)
        assert category is not None
        if category.status == "archived":
            raise CatalogValidationError("Archived categories cannot be moved")
        if payload.parent_id == category.id:
            raise CatalogValidationError("A category cannot be its own parent")
        if payload.parent_id is not None:
            parent = await self._repository.get_category(
                context=context, category_id=payload.parent_id
            )
            if parent is None or parent.status == "archived":
                raise CatalogValidationError("Parent category is unavailable")
            if await self._repository.category_has_descendant(
                context=context,
                category_id=category.id,
                possible_descendant_id=payload.parent_id,
            ):
                raise CatalogValidationError("A category cannot be moved below its descendant")
        category.parent_id = payload.parent_id
        category.sort_position = payload.sort_position
        category.version += 1
        category.updated_at = _now()
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="category.moved",
            subject_type="category",
            subject_id=category.id,
        )
        return category

    async def reorder_category(
        self,
        *,
        context: StoreAccessContext,
        category_id: UUID,
        expected_version: int,
        sort_position: int,
    ) -> Category:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        category = await self._repository.get_category(
            context=context, category_id=category_id, for_update=True
        )
        self._check_version(category, expected_version)
        assert category is not None
        if category.status == "archived":
            raise CatalogValidationError("Archived categories cannot be reordered")
        category.sort_position = sort_position
        category.version += 1
        category.updated_at = _now()
        self._audit.record_store_event(
            context=context,
            action="category.reordered",
            subject_type="category",
            subject_id=category.id,
        )
        return category

    async def archive_category(
        self, *, context: StoreAccessContext, category_id: UUID, expected_version: int
    ) -> Category:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        category = await self._repository.get_category(
            context=context, category_id=category_id, for_update=True
        )
        self._check_version(category, expected_version)
        assert category is not None
        if category.status == "archived":
            raise CatalogConflictError
        if await self._repository.category_has_live_children(
            context=context, category_id=category.id
        ):
            raise CatalogValidationError("Move or archive child categories first")
        now = _now()
        category.status = "archived"
        category.archived_at = now
        category.updated_at = now
        category.version += 1
        self._audit.record_store_event(
            context=context,
            action="category.archived",
            subject_type="category",
            subject_id=category.id,
        )
        return category

    async def list_collections(
        self,
        *,
        context: StoreAccessContext,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[Collection]:
        context.require(Permission.PRODUCT_READ)
        return await self._repository.list_collections(context=context, limit=limit, cursor=cursor)

    async def get_collection(
        self, *, context: StoreAccessContext, collection_id: UUID
    ) -> Collection:
        context.require(Permission.PRODUCT_READ)
        collection = await self._repository.get_collection(
            context=context, collection_id=collection_id
        )
        if collection is None:
            raise CatalogNotFoundError
        return collection

    async def create_collection(
        self, *, context: StoreAccessContext, payload: CollectionCreateRequest
    ) -> Collection:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        collection = Collection(
            store_id=context.store_id,
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
            status="draft",
            sort_position=payload.sort_position,
        )
        self._repository.add(collection)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="collection.created",
            subject_type="collection",
            subject_id=collection.id,
        )
        return collection

    async def update_collection(
        self,
        *,
        context: StoreAccessContext,
        collection_id: UUID,
        payload: CollectionUpdateRequest,
    ) -> Collection:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        collection = await self._repository.get_collection(
            context=context, collection_id=collection_id, for_update=True
        )
        self._check_version(collection, payload.expected_version)
        assert collection is not None
        if collection.status == "archived":
            raise CatalogValidationError("Archived collections cannot be updated")
        for field in payload.model_fields_set - {"expected_version"}:
            setattr(collection, field, getattr(payload, field))
        collection.version += 1
        collection.updated_at = _now()
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="collection.updated",
            subject_type="collection",
            subject_id=collection.id,
        )
        return collection

    async def reorder_collection(
        self,
        *,
        context: StoreAccessContext,
        collection_id: UUID,
        expected_version: int,
        sort_position: int,
    ) -> Collection:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        collection = await self._repository.get_collection(
            context=context, collection_id=collection_id, for_update=True
        )
        self._check_version(collection, expected_version)
        assert collection is not None
        if collection.status == "archived":
            raise CatalogValidationError("Archived collections cannot be reordered")
        collection.sort_position = sort_position
        collection.version += 1
        collection.updated_at = _now()
        self._audit.record_store_event(
            context=context,
            action="collection.reordered",
            subject_type="collection",
            subject_id=collection.id,
        )
        return collection

    async def archive_collection(
        self, *, context: StoreAccessContext, collection_id: UUID, expected_version: int
    ) -> Collection:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        collection = await self._repository.get_collection(
            context=context, collection_id=collection_id, for_update=True
        )
        self._check_version(collection, expected_version)
        assert collection is not None
        if collection.status == "archived":
            raise CatalogConflictError
        now = _now()
        collection.status = "archived"
        collection.archived_at = now
        collection.updated_at = now
        collection.version += 1
        self._audit.record_store_event(
            context=context,
            action="collection.archived",
            subject_type="collection",
            subject_id=collection.id,
        )
        return collection

    async def list_products(
        self, *, context: StoreAccessContext, limit: int, cursor: UUID | None
    ) -> list[Product]:
        context.require(Permission.PRODUCT_READ)
        return await self._repository.list_products(context=context, limit=limit, cursor=cursor)

    async def get_product(self, *, context: StoreAccessContext, product_id: UUID) -> Product:
        context.require(Permission.PRODUCT_READ)
        product = await self._repository.get_product(context=context, product_id=product_id)
        if product is None:
            raise CatalogNotFoundError
        return product

    async def create_product(
        self, *, context: StoreAccessContext, payload: ProductCreateRequest
    ) -> Product:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        product = Product(
            store_id=context.store_id,
            name=payload.name,
            slug=payload.slug,
            short_description=payload.short_description,
            description=payload.description,
            status="draft",
        )
        self._repository.add(product)
        await self._flush()
        if payload.description is not None:
            document, plain = legacy_document(payload.description)
            self._session.add(
                ProductDescription(
                    store_id=context.store_id,
                    product_id=product.id,
                    document=document,
                    schema_version=1,
                    plain_text=plain,
                )
            )
            await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product.created",
            subject_type="product",
            subject_id=product.id,
        )
        return product

    async def update_product(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        payload: ProductUpdateRequest,
    ) -> Product:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        product = await self._repository.get_product(
            context=context, product_id=product_id, for_update=True
        )
        self._check_version(product, payload.expected_version)
        assert product is not None
        if product.status == "archived":
            raise CatalogValidationError("Archived products cannot be updated")
        if payload.status == "active":
            raise ProductActivationUnavailableError(
                "Use the product activation endpoint after resolving readiness blockers"
            )
        if product.status == "active" and payload.status == "draft":
            raise CatalogValidationError("Active products cannot be returned to draft status")
        document_pair = (
            legacy_document(payload.description)
            if "description" in payload.model_fields_set
            else None
        )
        for field in payload.model_fields_set - {"expected_version"}:
            setattr(product, field, getattr(payload, field))
        if document_pair is not None:
            document, plain = document_pair
            rich = await self._attributes.description(context.store_id, product_id)
            if rich is None:
                self._session.add(
                    ProductDescription(
                        store_id=context.store_id,
                        product_id=product_id,
                        document=document,
                        schema_version=1,
                        plain_text=plain,
                    )
                )
            else:
                rich.document = document
                rich.plain_text = plain
                rich.updated_at = _now()
        product.version += 1
        product.updated_at = _now()
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product.updated",
            subject_type="product",
            subject_id=product.id,
        )
        return product

    async def archive_product(
        self, *, context: StoreAccessContext, product_id: UUID, expected_version: int
    ) -> Product:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        product = await self._repository.get_product(
            context=context, product_id=product_id, for_update=True
        )
        self._check_version(product, expected_version)
        assert product is not None
        if product.status == "archived":
            raise CatalogConflictError
        if await self._variants.has_current_variants(context=context, product_id=product.id):
            raise CatalogValidationError("Archive product variants before archiving the product")
        now = _now()
        product.status = "archived"
        product.archived_at = now
        product.updated_at = now
        product.version += 1
        self._audit.record_store_event(
            context=context,
            action="product.archived",
            subject_type="product",
            subject_id=product.id,
        )
        return product

    async def replace_category_assignments(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
        assignments: list[AssignmentInput],
    ) -> tuple[Product, list[ProductCategoryAssignment]]:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        product = await self._repository.get_product(
            context=context, product_id=product_id, for_update=True
        )
        self._check_version(product, expected_version)
        assert product is not None
        if product.status == "archived":
            raise CatalogValidationError("Archived products cannot be assigned")
        requested = {item.target_id: item.sort_position for item in assignments}
        available = await self._repository.get_available_categories(
            context=context, category_ids=set(requested)
        )
        if set(available) != set(requested):
            raise CatalogValidationError("One or more categories are unavailable")
        if product.status == "active":
            required_ids = {
                assignment.attribute_definition_id
                for category_id in requested
                for assignment in await self._attributes.assignments(context.store_id, category_id)
                if assignment.required
            }
            present_ids = {
                value.attribute_definition_id
                for value in await self._attributes.values(context.store_id, product_id)
            }
            if required_ids - present_ids:
                raise CatalogValidationError("Required category attributes are missing")
        current = await self._repository.current_category_assignments(
            context=context, product_id=product_id
        )
        changed = self._replace_assignments(
            current=current,
            requested=requested,
            context=context,
            product_id=product_id,
            assignment_type=ProductCategoryAssignment,
            target_field="category_id",
        )
        if changed:
            product.version += 1
            product.updated_at = _now()
            await self._flush()
            self._audit.record_store_event(
                context=context,
                action="product.categories_changed",
                subject_type="product",
                subject_id=product.id,
            )
        return product, await self._repository.current_category_assignments(
            context=context, product_id=product_id
        )

    async def replace_collection_assignments(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
        assignments: list[AssignmentInput],
    ) -> tuple[Product, list[ProductCollectionAssignment]]:
        context.require(Permission.PRODUCT_MANAGE)
        await self._lock_store(context)
        product = await self._repository.get_product(
            context=context, product_id=product_id, for_update=True
        )
        self._check_version(product, expected_version)
        assert product is not None
        if product.status == "archived":
            raise CatalogValidationError("Archived products cannot be assigned")
        requested = {item.target_id: item.sort_position for item in assignments}
        available = await self._repository.get_available_collections(
            context=context, collection_ids=set(requested)
        )
        if set(available) != set(requested):
            raise CatalogValidationError("One or more collections are unavailable")
        current = await self._repository.current_collection_assignments(
            context=context, product_id=product_id
        )
        changed = self._replace_assignments(
            current=current,
            requested=requested,
            context=context,
            product_id=product_id,
            assignment_type=ProductCollectionAssignment,
            target_field="collection_id",
        )
        if changed:
            product.version += 1
            product.updated_at = _now()
            await self._flush()
            self._audit.record_store_event(
                context=context,
                action="product.collections_changed",
                subject_type="product",
                subject_id=product.id,
            )
        return product, await self._repository.current_collection_assignments(
            context=context, product_id=product_id
        )

    def _replace_assignments(
        self,
        *,
        current: list[ProductCategoryAssignment] | list[ProductCollectionAssignment],
        requested: dict[UUID, int],
        context: StoreAccessContext,
        product_id: UUID,
        assignment_type: type[ProductCategoryAssignment] | type[ProductCollectionAssignment],
        target_field: str,
    ) -> bool:
        now = _now()
        existing = {getattr(row, target_field): row for row in current}
        changed = False
        for target_id, row in existing.items():
            if target_id not in requested:
                row.removed_at = now
                row.removed_by_user_id = context.principal_user_id
                changed = True
            elif row.sort_position != requested[target_id]:
                row.sort_position = requested[target_id]
                changed = True
        new_rows: list[ProductCategoryAssignment | ProductCollectionAssignment] = []
        for target_id, sort_position in requested.items():
            if target_id not in existing:
                values: dict[str, object] = {
                    "store_id": context.store_id,
                    "product_id": product_id,
                    target_field: target_id,
                    "sort_position": sort_position,
                    "assigned_by_user_id": context.principal_user_id,
                }
                new_rows.append(assignment_type(**values))
                changed = True
        self._repository.add_all(new_rows)
        return changed

    @staticmethod
    def _check_version(
        instance: Category | Collection | Product | None, expected_version: int
    ) -> None:
        if instance is None:
            raise CatalogNotFoundError
        if instance.version != expected_version:
            raise CatalogConflictError
