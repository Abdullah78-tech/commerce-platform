from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import and_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.collection import Collection
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.store import Store
from app.security.context import StoreAccessContext


class CatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_active_store(self, *, context: StoreAccessContext) -> bool:
        return (
            await self._session.scalar(
                select(Store.id)
                .where(
                    Store.id == context.store_id,
                    Store.status == "active",
                    Store.deleted_at.is_(None),
                )
                .with_for_update()
            )
            is not None
        )

    async def list_categories(
        self,
        *,
        context: StoreAccessContext,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[Category]:
        statement = select(Category).where(
            Category.store_id == context.store_id,
            Category.deleted_at.is_(None),
        )
        if cursor is not None:
            statement = statement.where(tuple_(Category.sort_position, Category.id) > cursor)
        result = await self._session.scalars(
            statement.order_by(Category.sort_position, Category.id).limit(limit + 1)
        )
        return list(result)

    async def get_category(
        self, *, context: StoreAccessContext, category_id: UUID, for_update: bool = False
    ) -> Category | None:
        statement = select(Category).where(
            Category.store_id == context.store_id,
            Category.id == category_id,
            Category.deleted_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def category_has_descendant(
        self, *, context: StoreAccessContext, category_id: UUID, possible_descendant_id: UUID
    ) -> bool:
        descendants = (
            select(Category.id)
            .where(
                Category.store_id == context.store_id,
                Category.parent_id == category_id,
                Category.deleted_at.is_(None),
            )
            .cte("category_descendants", recursive=True)
        )
        descendants = descendants.union_all(
            select(Category.id).join(
                descendants,
                and_(
                    Category.store_id == context.store_id,
                    Category.parent_id == descendants.c.id,
                    Category.deleted_at.is_(None),
                ),
            )
        )
        return (
            await self._session.scalar(
                select(descendants.c.id).where(descendants.c.id == possible_descendant_id)
            )
            is not None
        )

    async def category_has_live_children(
        self, *, context: StoreAccessContext, category_id: UUID
    ) -> bool:
        return (
            await self._session.scalar(
                select(Category.id)
                .where(
                    Category.store_id == context.store_id,
                    Category.parent_id == category_id,
                    Category.status.in_(("draft", "active")),
                    Category.deleted_at.is_(None),
                )
                .limit(1)
            )
            is not None
        )

    async def list_collections(
        self,
        *,
        context: StoreAccessContext,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[Collection]:
        statement = select(Collection).where(
            Collection.store_id == context.store_id,
            Collection.deleted_at.is_(None),
        )
        if cursor is not None:
            statement = statement.where(tuple_(Collection.sort_position, Collection.id) > cursor)
        result = await self._session.scalars(
            statement.order_by(Collection.sort_position, Collection.id).limit(limit + 1)
        )
        return list(result)

    async def get_collection(
        self, *, context: StoreAccessContext, collection_id: UUID, for_update: bool = False
    ) -> Collection | None:
        statement = select(Collection).where(
            Collection.store_id == context.store_id,
            Collection.id == collection_id,
            Collection.deleted_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_products(
        self, *, context: StoreAccessContext, limit: int, cursor: UUID | None
    ) -> list[Product]:
        statement = select(Product).where(
            Product.store_id == context.store_id,
            Product.deleted_at.is_(None),
        )
        if cursor is not None:
            statement = statement.where(Product.id > cursor)
        result = await self._session.scalars(statement.order_by(Product.id).limit(limit + 1))
        return list(result)

    async def get_product(
        self, *, context: StoreAccessContext, product_id: UUID, for_update: bool = False
    ) -> Product | None:
        statement = select(Product).where(
            Product.store_id == context.store_id,
            Product.id == product_id,
            Product.deleted_at.is_(None),
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_available_categories(
        self, *, context: StoreAccessContext, category_ids: set[UUID]
    ) -> dict[UUID, Category]:
        if not category_ids:
            return {}
        rows = await self._session.scalars(
            select(Category).where(
                Category.store_id == context.store_id,
                Category.id.in_(category_ids),
                Category.status != "archived",
                Category.deleted_at.is_(None),
            )
        )
        return {row.id: row for row in rows}

    async def get_available_collections(
        self, *, context: StoreAccessContext, collection_ids: set[UUID]
    ) -> dict[UUID, Collection]:
        if not collection_ids:
            return {}
        rows = await self._session.scalars(
            select(Collection).where(
                Collection.store_id == context.store_id,
                Collection.id.in_(collection_ids),
                Collection.status != "archived",
                Collection.deleted_at.is_(None),
            )
        )
        return {row.id: row for row in rows}

    async def current_category_assignments(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductCategoryAssignment]:
        rows = await self._session.scalars(
            select(ProductCategoryAssignment)
            .where(
                ProductCategoryAssignment.store_id == context.store_id,
                ProductCategoryAssignment.product_id == product_id,
                ProductCategoryAssignment.removed_at.is_(None),
            )
            .order_by(
                ProductCategoryAssignment.sort_position,
                ProductCategoryAssignment.category_id,
                ProductCategoryAssignment.id,
            )
        )
        return list(rows)

    async def current_collection_assignments(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductCollectionAssignment]:
        rows = await self._session.scalars(
            select(ProductCollectionAssignment)
            .where(
                ProductCollectionAssignment.store_id == context.store_id,
                ProductCollectionAssignment.product_id == product_id,
                ProductCollectionAssignment.removed_at.is_(None),
            )
            .order_by(
                ProductCollectionAssignment.sort_position,
                ProductCollectionAssignment.collection_id,
                ProductCollectionAssignment.id,
            )
        )
        return list(rows)

    def add(self, instance: object) -> None:
        self._session.add(instance)

    def add_all(self, instances: Sequence[object]) -> None:
        self._session.add_all(list(instances))
