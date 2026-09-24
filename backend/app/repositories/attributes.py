from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.category import Category
from app.models.product_category_assignment import ProductCategoryAssignment


class AttributeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def definitions(
        self,
        store_id: UUID,
        *,
        cursor: UUID | None = None,
        limit: int = 100,
        search: str | None = None,
    ) -> list[AttributeDefinition]:
        statement = select(AttributeDefinition).where(AttributeDefinition.store_id == store_id)
        if cursor is not None:
            statement = statement.where(AttributeDefinition.id > cursor)
        if search:
            statement = statement.where(AttributeDefinition.name.ilike(f"%{search}%"))
        return list(
            await self.session.scalars(statement.order_by(AttributeDefinition.id).limit(limit))
        )

    async def definition(
        self, store_id: UUID, definition_id: UUID, *, lock: bool = False
    ) -> AttributeDefinition | None:
        statement = select(AttributeDefinition).where(
            AttributeDefinition.store_id == store_id, AttributeDefinition.id == definition_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def definitions_by_ids(
        self, store_id: UUID, ids: set[UUID], *, lock: bool = False
    ) -> dict[UUID, AttributeDefinition]:
        if not ids:
            return {}
        statement = (
            select(AttributeDefinition)
            .where(AttributeDefinition.store_id == store_id, AttributeDefinition.id.in_(ids))
            .order_by(AttributeDefinition.id)
        )
        if lock:
            statement = statement.with_for_update()
        result = await self.session.scalars(statement)
        return {row.id: row for row in result}

    async def choices(
        self,
        store_id: UUID,
        definition_id: UUID,
        *,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[AttributeChoice]:
        statement = select(AttributeChoice).where(
            AttributeChoice.store_id == store_id,
            AttributeChoice.attribute_definition_id == definition_id,
        )
        if cursor is not None:
            statement = statement.where(
                tuple_(AttributeChoice.sort_position, AttributeChoice.id) > cursor
            )
        return list(
            await self.session.scalars(
                statement.order_by(AttributeChoice.sort_position, AttributeChoice.id).limit(limit)
            )
        )

    async def choice(
        self, store_id: UUID, definition_id: UUID, choice_id: UUID, *, lock: bool = False
    ) -> AttributeChoice | None:
        statement = select(AttributeChoice).where(
            AttributeChoice.store_id == store_id,
            AttributeChoice.attribute_definition_id == definition_id,
            AttributeChoice.id == choice_id,
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def choices_by_ids(
        self, store_id: UUID, definition_id: UUID, ids: set[UUID]
    ) -> dict[UUID, AttributeChoice]:
        if not ids:
            return {}
        rows = await self.session.scalars(
            select(AttributeChoice)
            .where(
                AttributeChoice.store_id == store_id,
                AttributeChoice.attribute_definition_id == definition_id,
                AttributeChoice.id.in_(ids),
            )
            .order_by(AttributeChoice.id)
            .with_for_update()
        )
        return {row.id: row for row in rows}

    async def choices_for_store(
        self, store_id: UUID, ids: set[UUID]
    ) -> dict[UUID, AttributeChoice]:
        if not ids:
            return {}
        rows = await self.session.scalars(
            select(AttributeChoice).where(
                AttributeChoice.store_id == store_id,
                AttributeChoice.id.in_(ids),
            )
        )
        return {row.id: row for row in rows}

    async def assignments(
        self, store_id: UUID, category_id: UUID
    ) -> list[CategoryAttributeAssignment]:
        return list(
            await self.session.scalars(
                select(CategoryAttributeAssignment)
                .where(
                    CategoryAttributeAssignment.store_id == store_id,
                    CategoryAttributeAssignment.category_id == category_id,
                    CategoryAttributeAssignment.removed_at.is_(None),
                )
                .order_by(
                    CategoryAttributeAssignment.sort_position,
                    CategoryAttributeAssignment.attribute_definition_id,
                )
            )
        )

    async def product_assignments(
        self, store_id: UUID, product_id: UUID
    ) -> list[tuple[UUID, CategoryAttributeAssignment]]:
        statement = (
            select(ProductCategoryAssignment.category_id, CategoryAttributeAssignment)
            .join(
                CategoryAttributeAssignment,
                (CategoryAttributeAssignment.store_id == ProductCategoryAssignment.store_id)
                & (
                    CategoryAttributeAssignment.category_id == ProductCategoryAssignment.category_id
                ),
            )
            .join(
                Category,
                (Category.store_id == ProductCategoryAssignment.store_id)
                & (Category.id == ProductCategoryAssignment.category_id),
            )
            .where(
                ProductCategoryAssignment.store_id == store_id,
                ProductCategoryAssignment.product_id == product_id,
                ProductCategoryAssignment.removed_at.is_(None),
                CategoryAttributeAssignment.removed_at.is_(None),
                Category.status != "archived",
                Category.deleted_at.is_(None),
            )
            .order_by(
                ProductCategoryAssignment.sort_position,
                ProductCategoryAssignment.category_id,
                CategoryAttributeAssignment.sort_position,
                CategoryAttributeAssignment.attribute_definition_id,
            )
        )
        return [
            (category_id, assignment)
            for category_id, assignment in (await self.session.execute(statement)).all()
        ]

    async def values(self, store_id: UUID, product_id: UUID) -> list[ProductAttributeValue]:
        return list(
            await self.session.scalars(
                select(ProductAttributeValue)
                .where(
                    ProductAttributeValue.store_id == store_id,
                    ProductAttributeValue.product_id == product_id,
                    ProductAttributeValue.removed_at.is_(None),
                )
                .order_by(
                    ProductAttributeValue.attribute_definition_id,
                    ProductAttributeValue.sort_position,
                    ProductAttributeValue.id,
                )
            )
        )

    async def description(self, store_id: UUID, product_id: UUID) -> ProductDescription | None:
        return await self.session.scalar(
            select(ProductDescription).where(
                ProductDescription.store_id == store_id,
                ProductDescription.product_id == product_id,
            )
        )

    def add(self, row: object) -> None:
        self.session.add(row)
