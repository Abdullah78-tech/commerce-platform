from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_value import ProductVariantValue
from app.models.selling_unit import SellingUnit
from app.security.context import StoreAccessContext


class VariantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def has_current_variants(self, *, context: StoreAccessContext, product_id: UUID) -> bool:
        return (
            await self._session.scalar(
                select(ProductVariant.id)
                .where(
                    ProductVariant.store_id == context.store_id,
                    ProductVariant.product_id == product_id,
                    ProductVariant.status.in_(("draft", "active")),
                    ProductVariant.deleted_at.is_(None),
                )
                .limit(1)
            )
            is not None
        )

    async def list_selling_units(self) -> list[SellingUnit]:
        return list(
            await self._session.scalars(
                select(SellingUnit)
                .where(SellingUnit.is_active.is_(True))
                .order_by(SellingUnit.code)
            )
        )

    async def get_active_unit(self, code: str) -> SellingUnit | None:
        return await self._session.scalar(
            select(SellingUnit).where(SellingUnit.code == code, SellingUnit.is_active.is_(True))
        )

    async def list_options(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductOption]:
        return list(
            await self._session.scalars(
                select(ProductOption)
                .where(
                    ProductOption.store_id == context.store_id,
                    ProductOption.product_id == product_id,
                )
                .order_by(ProductOption.sort_position, ProductOption.id)
            )
        )

    async def get_option(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        for_update: bool = False,
    ) -> ProductOption | None:
        statement = select(ProductOption).where(
            ProductOption.store_id == context.store_id,
            ProductOption.product_id == product_id,
            ProductOption.id == option_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def active_option_count(self, *, context: StoreAccessContext, product_id: UUID) -> int:
        return len(
            [
                row
                for row in await self.list_options(context=context, product_id=product_id)
                if row.status == "active"
            ]
        )

    async def list_values(
        self, *, context: StoreAccessContext, product_id: UUID, option_id: UUID
    ) -> list[ProductOptionValue]:
        return list(
            await self._session.scalars(
                select(ProductOptionValue)
                .where(
                    ProductOptionValue.store_id == context.store_id,
                    ProductOptionValue.product_id == product_id,
                    ProductOptionValue.option_id == option_id,
                )
                .order_by(ProductOptionValue.sort_position, ProductOptionValue.id)
            )
        )

    async def get_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID,
        for_update: bool = False,
    ) -> ProductOptionValue | None:
        statement = select(ProductOptionValue).where(
            ProductOptionValue.store_id == context.store_id,
            ProductOptionValue.product_id == product_id,
            ProductOptionValue.option_id == option_id,
            ProductOptionValue.id == value_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def active_value_count(
        self, *, context: StoreAccessContext, product_id: UUID, option_id: UUID
    ) -> int:
        return len(
            [
                row
                for row in await self.list_values(
                    context=context, product_id=product_id, option_id=option_id
                )
                if row.status == "active"
            ]
        )

    async def get_variant(
        self,
        *,
        context: StoreAccessContext,
        variant_id: UUID,
        product_id: UUID | None = None,
        for_update: bool = False,
    ) -> ProductVariant | None:
        statement = select(ProductVariant).where(
            ProductVariant.store_id == context.store_id,
            ProductVariant.id == variant_id,
            ProductVariant.deleted_at.is_(None),
        )
        if product_id is not None:
            statement = statement.where(ProductVariant.product_id == product_id)
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def variants_by_keys(
        self, *, context: StoreAccessContext, product_id: UUID, keys: set[str]
    ) -> dict[str, ProductVariant]:
        if not keys:
            return {}
        rows = await self._session.scalars(
            select(ProductVariant)
            .where(
                ProductVariant.store_id == context.store_id,
                ProductVariant.product_id == product_id,
                ProductVariant.combination_key.in_(keys),
                ProductVariant.deleted_at.is_(None),
            )
            .order_by(ProductVariant.status, ProductVariant.id)
        )
        result: dict[str, ProductVariant] = {}
        for row in rows:
            if row.combination_key not in result or row.status != "archived":
                result[row.combination_key] = row
        return result

    async def selections_for_variants(
        self, *, context: StoreAccessContext, variant_ids: set[UUID]
    ) -> dict[UUID, list[ProductVariantValue]]:
        if not variant_ids:
            return {}
        rows = await self._session.scalars(
            select(ProductVariantValue)
            .where(
                ProductVariantValue.store_id == context.store_id,
                ProductVariantValue.variant_id.in_(variant_ids),
            )
            .order_by(ProductVariantValue.option_id)
        )
        result: dict[UUID, list[ProductVariantValue]] = {}
        for row in rows:
            result.setdefault(row.variant_id, []).append(row)
        return result

    async def option_has_current_variants(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID | None = None,
    ) -> bool:
        statement = (
            select(ProductVariantValue.variant_id)
            .join(
                ProductVariant,
                (ProductVariant.store_id == ProductVariantValue.store_id)
                & (ProductVariant.product_id == ProductVariantValue.product_id)
                & (ProductVariant.id == ProductVariantValue.variant_id),
            )
            .where(
                ProductVariantValue.store_id == context.store_id,
                ProductVariantValue.product_id == product_id,
                ProductVariantValue.option_id == option_id,
                ProductVariant.status.in_(("draft", "active")),
                ProductVariant.deleted_at.is_(None),
            )
        )
        if value_id is not None:
            statement = statement.where(ProductVariantValue.value_id == value_id)
        return await self._session.scalar(statement.limit(1)) is not None

    async def search_variants(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID | None,
        status: str | None,
        sku: str | None,
        barcode: str | None,
        option_value_id: UUID | None,
        selling_unit_code: str | None,
        missing_sku: bool,
        missing_barcode: bool,
        after_id: UUID | None,
        limit: int,
    ) -> list[ProductVariant]:
        statement = select(ProductVariant).where(
            ProductVariant.store_id == context.store_id, ProductVariant.deleted_at.is_(None)
        )
        if product_id is not None:
            statement = statement.where(ProductVariant.product_id == product_id)
        if status is not None:
            statement = statement.where(ProductVariant.status == status)
        if sku is not None:
            statement = statement.where(ProductVariant.sku == sku)
        if barcode is not None:
            statement = statement.where(ProductVariant.barcode == barcode)
        if selling_unit_code is not None:
            statement = statement.where(ProductVariant.selling_unit_code == selling_unit_code)
        if missing_sku:
            statement = statement.where(ProductVariant.sku.is_(None))
        if missing_barcode:
            statement = statement.where(ProductVariant.barcode.is_(None))
        if option_value_id is not None:
            statement = statement.where(
                exists(
                    select(ProductVariantValue.variant_id).where(
                        ProductVariantValue.store_id == context.store_id,
                        ProductVariantValue.product_id == ProductVariant.product_id,
                        ProductVariantValue.variant_id == ProductVariant.id,
                        ProductVariantValue.value_id == option_value_id,
                    )
                )
            )
        if after_id is not None:
            statement = statement.where(ProductVariant.id > after_id)
        return list(
            await self._session.scalars(statement.order_by(ProductVariant.id).limit(limit + 1))
        )

    def add(self, instance: object) -> None:
        self._session.add(instance)

    def add_all(self, instances: list[object]) -> None:
        self._session.add_all(instances)
