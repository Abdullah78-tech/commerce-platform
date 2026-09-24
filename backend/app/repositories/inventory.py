"""Store-scoped inventory reads and deterministic row selection."""

from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory import (
    InventoryLevel,
    InventoryLocation,
    InventoryMovement,
    InventoryOperation,
)


class InventoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def location(
        self, store_id: UUID, location_id: UUID, *, lock: bool = False
    ) -> InventoryLocation | None:
        statement = select(InventoryLocation).where(
            InventoryLocation.store_id == store_id, InventoryLocation.id == location_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def locations(
        self,
        store_id: UUID,
        *,
        cursor: UUID | None,
        limit: int,
        search: str | None,
        status: str | None,
    ) -> list[InventoryLocation]:
        statement = select(InventoryLocation).where(InventoryLocation.store_id == store_id)
        if cursor is not None:
            statement = statement.where(InventoryLocation.id > cursor)
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            statement = statement.where(
                or_(
                    InventoryLocation.code.ilike(pattern, escape="\\"),
                    InventoryLocation.name.ilike(pattern, escape="\\"),
                )
            )
        if status is not None:
            statement = statement.where(InventoryLocation.status == status)
        return list(
            await self.session.scalars(statement.order_by(InventoryLocation.id).limit(limit + 1))
        )

    async def location_has_stock(self, store_id: UUID, location_id: UUID) -> bool:
        return (
            await self.session.scalar(
                select(InventoryLevel.id)
                .where(
                    InventoryLevel.store_id == store_id,
                    InventoryLevel.location_id == location_id,
                    or_(
                        InventoryLevel.on_hand_quantity != 0, InventoryLevel.reserved_quantity != 0
                    ),
                )
                .limit(1)
            )
            is not None
        )

    async def level(
        self, store_id: UUID, level_id: UUID, *, lock: bool = False
    ) -> InventoryLevel | None:
        statement = select(InventoryLevel).where(
            InventoryLevel.store_id == store_id, InventoryLevel.id == level_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def level_at(
        self, store_id: UUID, location_id: UUID, variant_id: UUID
    ) -> InventoryLevel | None:
        return await self.session.scalar(
            select(InventoryLevel).where(
                InventoryLevel.store_id == store_id,
                InventoryLevel.location_id == location_id,
                InventoryLevel.variant_id == variant_id,
            )
        )

    async def levels(
        self,
        store_id: UUID,
        *,
        cursor: UUID | None,
        limit: int,
        product_id: UUID | None,
        variant_id: UUID | None,
        location_id: UUID | None,
        availability_state: str | None,
        low_stock: bool | None,
    ) -> list[InventoryLevel]:
        available = func.greatest(
            InventoryLevel.on_hand_quantity
            - InventoryLevel.reserved_quantity
            - InventoryLevel.safety_stock_quantity,
            0,
        )
        statement = (
            select(InventoryLevel)
            .join(
                InventoryLocation,
                and_(
                    InventoryLocation.store_id == InventoryLevel.store_id,
                    InventoryLocation.id == InventoryLevel.location_id,
                ),
            )
            .where(InventoryLevel.store_id == store_id, InventoryLocation.status == "active")
        )
        if cursor is not None:
            statement = statement.where(InventoryLevel.id > cursor)
        if product_id is not None:
            statement = statement.where(InventoryLevel.product_id == product_id)
        if variant_id is not None:
            statement = statement.where(InventoryLevel.variant_id == variant_id)
        if location_id is not None:
            statement = statement.where(InventoryLevel.location_id == location_id)
        if availability_state == "in_stock":
            statement = statement.where(available > InventoryLevel.low_stock_threshold)
        elif availability_state == "low_stock":
            statement = statement.where(
                available > 0, available <= InventoryLevel.low_stock_threshold
            )
        elif availability_state == "backorder":
            statement = statement.where(available == 0, InventoryLevel.allow_backorder.is_(True))
        elif availability_state == "out_of_stock":
            statement = statement.where(available == 0, InventoryLevel.allow_backorder.is_(False))
        if low_stock is not None:
            condition = and_(available > 0, available <= InventoryLevel.low_stock_threshold)
            statement = statement.where(condition if low_stock else ~condition)
        return list(
            await self.session.scalars(statement.order_by(InventoryLevel.id).limit(limit + 1))
        )

    async def variant_levels(
        self, store_id: UUID, product_id: UUID, variant_id: UUID
    ) -> list[InventoryLevel]:
        statement = (
            select(InventoryLevel)
            .join(
                InventoryLocation,
                and_(
                    InventoryLocation.store_id == InventoryLevel.store_id,
                    InventoryLocation.id == InventoryLevel.location_id,
                ),
            )
            .where(
                InventoryLevel.store_id == store_id,
                InventoryLevel.product_id == product_id,
                InventoryLevel.variant_id == variant_id,
                InventoryLocation.status == "active",
            )
            .order_by(InventoryLocation.fulfillment_priority, InventoryLocation.id)
        )
        return list(await self.session.scalars(statement))

    async def operation(self, store_id: UUID, key: str) -> InventoryOperation | None:
        return await self.session.scalar(
            select(InventoryOperation).where(
                InventoryOperation.store_id == store_id, InventoryOperation.idempotency_key == key
            )
        )

    async def has_opening_stock(self, store_id: UUID, level_id: UUID) -> bool:
        return (
            await self.session.scalar(
                select(InventoryMovement.id)
                .where(
                    InventoryMovement.store_id == store_id,
                    InventoryMovement.inventory_level_id == level_id,
                    InventoryMovement.reason_code == "opening_stock",
                )
                .limit(1)
            )
            is not None
        )

    async def movements(
        self,
        store_id: UUID,
        *,
        cursor: UUID | None,
        limit: int,
        level_id: UUID | None,
        product_id: UUID | None,
        variant_id: UUID | None,
        location_id: UUID | None,
    ) -> list[InventoryMovement]:
        statement = select(InventoryMovement).where(InventoryMovement.store_id == store_id)
        if cursor is not None:
            statement = statement.where(InventoryMovement.id > cursor)
        if level_id is not None:
            statement = statement.where(InventoryMovement.inventory_level_id == level_id)
        if product_id is not None:
            statement = statement.where(InventoryMovement.product_id == product_id)
        if variant_id is not None:
            statement = statement.where(InventoryMovement.variant_id == variant_id)
        if location_id is not None:
            statement = statement.where(InventoryMovement.location_id == location_id)
        return list(
            await self.session.scalars(statement.order_by(InventoryMovement.id).limit(limit + 1))
        )
