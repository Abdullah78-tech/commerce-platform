"""Store-scoped media queries; callers acquire store and product locks for writes."""

from uuid import UUID

from sqlalchemy import select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.product import Product


class MediaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def asset(
        self, store_id: UUID, asset_id: UUID, *, lock: bool = False
    ) -> MediaAsset | None:
        statement = select(MediaAsset).where(
            MediaAsset.store_id == store_id, MediaAsset.id == asset_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def assets_by_ids(self, store_id: UUID, ids: set[UUID]) -> dict[UUID, MediaAsset]:
        if not ids:
            return {}
        rows = await self.session.scalars(
            select(MediaAsset).where(MediaAsset.store_id == store_id, MediaAsset.id.in_(ids))
        )
        return {row.id: row for row in rows}

    async def list_assets(
        self, store_id: UUID, *, cursor: UUID | None, limit: int, status: str | None
    ) -> list[MediaAsset]:
        statement = select(MediaAsset).where(MediaAsset.store_id == store_id)
        if cursor is not None:
            statement = statement.where(MediaAsset.id > cursor)
        if status is not None:
            statement = statement.where(MediaAsset.status == status)
        return list(await self.session.scalars(statement.order_by(MediaAsset.id).limit(limit + 1)))

    async def product_gallery(
        self, store_id: UUID, product_id: UUID
    ) -> list[ProductMediaAssignment]:
        return list(
            await self.session.scalars(
                select(ProductMediaAssignment)
                .where(
                    ProductMediaAssignment.store_id == store_id,
                    ProductMediaAssignment.product_id == product_id,
                    ProductMediaAssignment.removed_at.is_(None),
                )
                .order_by(ProductMediaAssignment.sort_position, ProductMediaAssignment.id)
            )
        )

    async def variant_gallery(
        self, store_id: UUID, product_id: UUID, variant_id: UUID
    ) -> list[VariantMediaAssignment]:
        return list(
            await self.session.scalars(
                select(VariantMediaAssignment)
                .where(
                    VariantMediaAssignment.store_id == store_id,
                    VariantMediaAssignment.product_id == product_id,
                    VariantMediaAssignment.variant_id == variant_id,
                    VariantMediaAssignment.removed_at.is_(None),
                )
                .order_by(VariantMediaAssignment.sort_position, VariantMediaAssignment.id)
            )
        )

    async def primary_asset(
        self, store_id: UUID, product_id: UUID
    ) -> tuple[ProductMediaAssignment, MediaAsset | None] | None:
        row = await self.session.execute(
            select(ProductMediaAssignment, MediaAsset)
            .outerjoin(
                MediaAsset,
                (MediaAsset.store_id == ProductMediaAssignment.store_id)
                & (MediaAsset.id == ProductMediaAssignment.asset_id),
            )
            .where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.product_id == product_id,
                ProductMediaAssignment.removed_at.is_(None),
                ProductMediaAssignment.is_primary.is_(True),
            )
        )
        result = row.one_or_none()
        return (result[0], result[1]) if result is not None else None

    async def product_ids_using_asset(self, store_id: UUID, asset_id: UUID) -> list[UUID]:
        product_assignments = select(ProductMediaAssignment.product_id).where(
            ProductMediaAssignment.store_id == store_id,
            ProductMediaAssignment.asset_id == asset_id,
            ProductMediaAssignment.removed_at.is_(None),
        )
        variant_assignments = select(VariantMediaAssignment.product_id).where(
            VariantMediaAssignment.store_id == store_id,
            VariantMediaAssignment.asset_id == asset_id,
            VariantMediaAssignment.removed_at.is_(None),
        )
        rows = await self.session.scalars(union(product_assignments, variant_assignments))
        return sorted(set(rows))

    async def active_product_uses_asset(self, store_id: UUID, asset_id: UUID) -> bool:
        product_assignments = select(ProductMediaAssignment.product_id).where(
            ProductMediaAssignment.store_id == store_id,
            ProductMediaAssignment.asset_id == asset_id,
            ProductMediaAssignment.removed_at.is_(None),
        )
        variant_assignments = select(VariantMediaAssignment.product_id).where(
            VariantMediaAssignment.store_id == store_id,
            VariantMediaAssignment.asset_id == asset_id,
            VariantMediaAssignment.removed_at.is_(None),
        )
        used = union(product_assignments, variant_assignments).subquery()
        return (
            await self.session.scalar(
                select(Product.id)
                .where(
                    Product.store_id == store_id,
                    Product.id.in_(select(used.c.product_id)),
                    Product.status == "active",
                )
                .limit(1)
            )
            is not None
        )
