from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.currency import Currency
from app.models.price_list import PriceList
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.product_variant_value import ProductVariantValue
from app.models.selling_unit import SellingUnit
from app.models.store_currency_settings import StoreCurrencySettings
from app.security.context import StoreAccessContext


@dataclass(frozen=True, slots=True)
class VariantPriceView:
    price: ProductVariantPrice
    currency_code: str
    currency_minor_unit: int


class PricingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _price_view_statement():
        return (
            select(ProductVariantPrice, PriceList.currency_code, Currency.minor_unit_count)
            .join(
                PriceList,
                (PriceList.store_id == ProductVariantPrice.store_id)
                & (PriceList.id == ProductVariantPrice.price_list_id),
            )
            .join(Currency, Currency.code == PriceList.currency_code)
        )

    @staticmethod
    def _view(row: tuple[ProductVariantPrice, str, int | None]) -> VariantPriceView:
        price, currency_code, minor_unit = row
        if minor_unit is None:
            raise RuntimeError("A sellable price must use a currency with a minor unit")
        return VariantPriceView(price, currency_code, minor_unit)

    async def list_variant_prices(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
    ) -> list[VariantPriceView]:
        rows = await self._session.execute(
            self._price_view_statement()
            .where(
                ProductVariantPrice.store_id == context.store_id,
                ProductVariantPrice.product_id == product_id,
                ProductVariantPrice.product_variant_id == variant_id,
            )
            .order_by(PriceList.currency_code, ProductVariantPrice.price_list_id)
        )
        return [self._view(row) for row in rows.tuples()]

    async def search_product_prices(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID | None,
        price_list_id: UUID | None,
        limit: int,
    ) -> list[VariantPriceView]:
        statement = self._price_view_statement().where(
            ProductVariantPrice.store_id == context.store_id,
            ProductVariantPrice.product_id == product_id,
        )
        if variant_id is not None:
            statement = statement.where(ProductVariantPrice.product_variant_id == variant_id)
        if price_list_id is not None:
            statement = statement.where(ProductVariantPrice.price_list_id == price_list_id)
        rows = await self._session.execute(
            statement.order_by(
                ProductVariantPrice.product_variant_id,
                ProductVariantPrice.price_list_id,
            ).limit(limit)
        )
        return [self._view(row) for row in rows.tuples()]

    async def get_price_view(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        price_id: UUID,
    ) -> VariantPriceView | None:
        row = (
            await self._session.execute(
                self._price_view_statement().where(
                    ProductVariantPrice.store_id == context.store_id,
                    ProductVariantPrice.product_id == product_id,
                    ProductVariantPrice.product_variant_id == variant_id,
                    ProductVariantPrice.id == price_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        price, currency_code, minor_unit = row
        if minor_unit is None:
            raise RuntimeError("A sellable price must use a currency with a minor unit")
        return VariantPriceView(price, currency_code, minor_unit)

    async def get_price_by_pair(
        self,
        *,
        context: StoreAccessContext,
        variant_id: UUID,
        price_list_id: UUID,
        for_update: bool = False,
    ) -> ProductVariantPrice | None:
        statement = select(ProductVariantPrice).where(
            ProductVariantPrice.store_id == context.store_id,
            ProductVariantPrice.product_variant_id == variant_id,
            ProductVariantPrice.price_list_id == price_list_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_price(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        price_id: UUID,
        for_update: bool = False,
    ) -> ProductVariantPrice | None:
        statement = select(ProductVariantPrice).where(
            ProductVariantPrice.store_id == context.store_id,
            ProductVariantPrice.product_id == product_id,
            ProductVariantPrice.product_variant_id == variant_id,
            ProductVariantPrice.id == price_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def prices_by_pairs(
        self,
        *,
        context: StoreAccessContext,
        pairs: set[tuple[UUID, UUID]],
        for_update: bool = False,
    ) -> dict[tuple[UUID, UUID], ProductVariantPrice]:
        if not pairs:
            return {}
        statement = (
            select(ProductVariantPrice)
            .where(
                ProductVariantPrice.store_id == context.store_id,
                tuple_(
                    ProductVariantPrice.product_variant_id,
                    ProductVariantPrice.price_list_id,
                ).in_(pairs),
            )
            .order_by(
                ProductVariantPrice.product_variant_id,
                ProductVariantPrice.price_list_id,
            )
        )
        if for_update:
            statement = statement.with_for_update()
        rows = await self._session.scalars(statement)
        return {(row.product_variant_id, row.price_list_id): row for row in rows}

    async def views_by_pairs(
        self,
        *,
        context: StoreAccessContext,
        pairs: set[tuple[UUID, UUID]],
    ) -> dict[tuple[UUID, UUID], VariantPriceView]:
        if not pairs:
            return {}
        rows = await self._session.execute(
            self._price_view_statement()
            .where(
                ProductVariantPrice.store_id == context.store_id,
                tuple_(
                    ProductVariantPrice.product_variant_id,
                    ProductVariantPrice.price_list_id,
                ).in_(pairs),
            )
            .order_by(
                ProductVariantPrice.product_variant_id,
                ProductVariantPrice.price_list_id,
            )
        )
        views = [self._view(row) for row in rows.tuples()]
        return {(view.price.product_variant_id, view.price.price_list_id): view for view in views}

    async def variants_by_ids(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_ids: set[UUID],
        for_update: bool = False,
    ) -> dict[UUID, ProductVariant]:
        if not variant_ids:
            return {}
        statement = (
            select(ProductVariant)
            .where(
                ProductVariant.store_id == context.store_id,
                ProductVariant.product_id == product_id,
                ProductVariant.id.in_(variant_ids),
                ProductVariant.deleted_at.is_(None),
            )
            .order_by(ProductVariant.id)
        )
        if for_update:
            statement = statement.with_for_update()
        return {row.id: row for row in await self._session.scalars(statement)}

    async def price_lists_by_ids(
        self,
        *,
        context: StoreAccessContext,
        price_list_ids: set[UUID],
    ) -> dict[UUID, PriceList]:
        if not price_list_ids:
            return {}
        statement = (
            select(PriceList)
            .where(PriceList.store_id == context.store_id, PriceList.id.in_(price_list_ids))
            .order_by(PriceList.id)
        )
        return {row.id: row for row in await self._session.scalars(statement)}

    async def currency_settings(
        self, *, context: StoreAccessContext
    ) -> StoreCurrencySettings | None:
        return await self._session.get(StoreCurrencySettings, context.store_id)

    async def default_price_list(self, *, context: StoreAccessContext) -> PriceList | None:
        statement = (
            select(PriceList)
            .where(PriceList.store_id == context.store_id, PriceList.is_default.is_(True))
            .order_by(PriceList.archived_at.asc().nulls_first(), PriceList.id)
        )
        return await self._session.scalar(statement.limit(1))

    async def currency(self, code: str) -> Currency | None:
        return await self._session.get(Currency, code)

    async def selling_unit(self, code: str) -> SellingUnit | None:
        return await self._session.get(SellingUnit, code)

    async def product_variants(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        for_update: bool = False,
    ) -> list[ProductVariant]:
        statement = (
            select(ProductVariant)
            .where(
                ProductVariant.store_id == context.store_id,
                ProductVariant.product_id == product_id,
                ProductVariant.deleted_at.is_(None),
            )
            .order_by(ProductVariant.id)
        )
        if for_update:
            statement = statement.with_for_update()
        return list(await self._session.scalars(statement))

    async def product_options(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductOption]:
        return list(
            await self._session.scalars(
                select(ProductOption)
                .where(
                    ProductOption.store_id == context.store_id,
                    ProductOption.product_id == product_id,
                )
                .order_by(ProductOption.id)
            )
        )

    async def product_option_values(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductOptionValue]:
        return list(
            await self._session.scalars(
                select(ProductOptionValue)
                .where(
                    ProductOptionValue.store_id == context.store_id,
                    ProductOptionValue.product_id == product_id,
                )
                .order_by(ProductOptionValue.id)
            )
        )

    async def variant_selections(
        self, *, context: StoreAccessContext, product_id: UUID, variant_id: UUID
    ) -> list[ProductVariantValue]:
        return list(
            await self._session.scalars(
                select(ProductVariantValue)
                .where(
                    ProductVariantValue.store_id == context.store_id,
                    ProductVariantValue.product_id == product_id,
                    ProductVariantValue.variant_id == variant_id,
                )
                .order_by(ProductVariantValue.option_id)
            )
        )

    async def combination_conflicts(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant: ProductVariant,
    ) -> bool:
        return (
            await self._session.scalar(
                select(ProductVariant.id)
                .where(
                    ProductVariant.store_id == context.store_id,
                    ProductVariant.product_id == product_id,
                    ProductVariant.id != variant.id,
                    ProductVariant.combination_key == variant.combination_key,
                    ProductVariant.status.in_(("draft", "active")),
                    ProductVariant.deleted_at.is_(None),
                )
                .limit(1)
            )
            is not None
        )

    def add(self, instance: object) -> None:
        self._session.add(instance)
