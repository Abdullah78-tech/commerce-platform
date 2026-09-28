"""Read-only, store-scoped queries for the public storefront."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, exists, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.category import Category
from app.models.collection import Collection
from app.models.currency import Currency
from app.models.inventory import InventoryLevel, InventoryLocation
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.product_variant_value import ProductVariantValue
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_domain import StoreDomain


@dataclass(frozen=True, slots=True)
class StorefrontCurrency:
    code: str
    minor_unit_count: int
    price_list_id: UUID


@dataclass(frozen=True, slots=True)
class ResolvedAttributeFilter:
    definition_id: UUID
    field: str
    value: str | int | Decimal | bool | date | UUID


class StorefrontRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def resolve_domain(self, hostname: str) -> list[tuple[Store, StoreDomain]]:
        rows = await self.session.execute(
            select(Store, StoreDomain)
            .join(StoreDomain, StoreDomain.store_id == Store.id)
            .where(
                StoreDomain.hostname == hostname,
                StoreDomain.verified_at.is_not(None),
                StoreDomain.deleted_at.is_(None),
                Store.status == "active",
                Store.deleted_at.is_(None),
            )
            .limit(2)
        )
        return [(row[0], row[1]) for row in rows.all()]

    async def currency(self, store_id: UUID) -> StorefrontCurrency | None:
        row = (
            await self.session.execute(
                select(Currency.code, Currency.minor_unit_count, PriceList.id)
                .join(
                    StoreCurrencySettings,
                    StoreCurrencySettings.default_currency_code == Currency.code,
                )
                .join(
                    PriceList,
                    and_(
                        PriceList.store_id == StoreCurrencySettings.store_id,
                        PriceList.currency_code == Currency.code,
                    ),
                )
                .where(
                    StoreCurrencySettings.store_id == store_id,
                    Currency.is_active.is_(True),
                    Currency.is_storefront_selectable.is_(True),
                    Currency.minor_unit_count.is_not(None),
                    PriceList.is_default.is_(True),
                    PriceList.status == "active",
                    PriceList.archived_at.is_(None),
                )
                .limit(2)
            )
        ).one_or_none()
        if row is None or row.minor_unit_count is None:
            return None
        return StorefrontCurrency(row.code, row.minor_unit_count, row.id)

    async def categories(
        self, store_id: UUID, *, cursor: tuple[int, UUID] | None, limit: int
    ) -> list[tuple[Category, str | None]]:
        parent = aliased(Category)
        statement = (
            select(Category, parent.slug)
            .outerjoin(
                parent,
                and_(
                    parent.store_id == Category.store_id,
                    parent.id == Category.parent_id,
                    parent.status == "active",
                    parent.deleted_at.is_(None),
                ),
            )
            .where(
                Category.store_id == store_id,
                Category.status == "active",
                Category.deleted_at.is_(None),
            )
        )
        if cursor is not None:
            position, identifier = cursor
            statement = statement.where(
                or_(
                    Category.sort_position > position,
                    and_(Category.sort_position == position, Category.id > identifier),
                )
            )
        rows = await self.session.execute(
            statement.order_by(Category.sort_position, Category.id).limit(limit + 1)
        )
        return [(row[0], row[1]) for row in rows.all()]

    async def category(self, store_id: UUID, slug: str) -> tuple[Category, str | None] | None:
        parent = aliased(Category)
        row = (
            await self.session.execute(
                select(Category, parent.slug)
                .outerjoin(
                    parent,
                    and_(
                        parent.store_id == Category.store_id,
                        parent.id == Category.parent_id,
                        parent.status == "active",
                        parent.deleted_at.is_(None),
                    ),
                )
                .where(
                    Category.store_id == store_id,
                    Category.slug == slug,
                    Category.status == "active",
                    Category.deleted_at.is_(None),
                )
            )
        ).one_or_none()
        return None if row is None else (row[0], row[1])

    async def collections(
        self, store_id: UUID, *, cursor: tuple[int, UUID] | None, limit: int
    ) -> list[Collection]:
        statement = select(Collection).where(
            Collection.store_id == store_id,
            Collection.status == "active",
            Collection.deleted_at.is_(None),
        )
        if cursor is not None:
            position, identifier = cursor
            statement = statement.where(
                or_(
                    Collection.sort_position > position,
                    and_(Collection.sort_position == position, Collection.id > identifier),
                )
            )
        return list(
            await self.session.scalars(
                statement.order_by(Collection.sort_position, Collection.id).limit(limit + 1)
            )
        )

    async def collection(self, store_id: UUID, slug: str) -> Collection | None:
        return await self.session.scalar(
            select(Collection).where(
                Collection.store_id == store_id,
                Collection.slug == slug,
                Collection.status == "active",
                Collection.deleted_at.is_(None),
            )
        )

    def _price_subquery(self, store_id: UUID, price_list_id: UUID):
        return (
            select(
                ProductVariant.product_id.label("product_id"),
                func.min(ProductVariantPrice.amount_minor).label("minimum_price"),
            )
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .where(
                ProductVariant.store_id == store_id,
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
            )
            .group_by(ProductVariant.product_id)
            .subquery()
        )

    def _primary_exists(self, store_id: UUID):
        return exists(
            select(ProductMediaAssignment.id)
            .join(
                MediaAsset,
                and_(
                    MediaAsset.store_id == ProductMediaAssignment.store_id,
                    MediaAsset.id == ProductMediaAssignment.asset_id,
                ),
            )
            .where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.product_id == Product.id,
                ProductMediaAssignment.removed_at.is_(None),
                ProductMediaAssignment.is_primary.is_(True),
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
            )
            .correlate(Product)
        )

    def _public_product_statement(self, store_id: UUID, price_list_id: UUID):
        prices = self._price_subquery(store_id, price_list_id)
        return (
            select(Product, prices.c.minimum_price)
            .join(prices, prices.c.product_id == Product.id)
            .where(
                Product.store_id == store_id,
                Product.status == "active",
                Product.deleted_at.is_(None),
                Product.published_at.is_not(None),
                self._primary_exists(store_id),
            )
        ), prices

    async def products(
        self,
        store_id: UUID,
        price_list_id: UUID,
        *,
        limit: int,
        sort: str,
        cursor: tuple[str, UUID] | None,
        search: str | None,
        category_slug: str | None,
        collection_slug: str | None,
        minimum_price: int | None,
        maximum_price: int | None,
        available_only: bool,
        attributes: list[ResolvedAttributeFilter],
    ) -> list[tuple[Product, int, str]]:
        statement, prices = self._public_product_statement(store_id, price_list_id)
        if search:
            query = func.plainto_tsquery("simple", search)
            search_matches = union_all(
                select(Product.id.label("product_id")).where(
                    Product.store_id == store_id,
                    Product.search_vector.op("@@")(query),
                ),
                select(ProductDescription.product_id.label("product_id")).where(
                    ProductDescription.store_id == store_id,
                    ProductDescription.search_vector.op("@@")(query),
                ),
            ).subquery()
            statement = statement.where(Product.id.in_(select(search_matches.c.product_id)))
        if category_slug:
            statement = statement.where(
                exists(
                    select(ProductCategoryAssignment.id)
                    .join(
                        Category,
                        and_(
                            Category.store_id == ProductCategoryAssignment.store_id,
                            Category.id == ProductCategoryAssignment.category_id,
                        ),
                    )
                    .where(
                        ProductCategoryAssignment.store_id == store_id,
                        ProductCategoryAssignment.product_id == Product.id,
                        ProductCategoryAssignment.removed_at.is_(None),
                        Category.slug == category_slug,
                        Category.status == "active",
                        Category.deleted_at.is_(None),
                    )
                    .correlate(Product)
                )
            )
        if collection_slug:
            statement = statement.where(
                exists(
                    select(ProductCollectionAssignment.id)
                    .join(
                        Collection,
                        and_(
                            Collection.store_id == ProductCollectionAssignment.store_id,
                            Collection.id == ProductCollectionAssignment.collection_id,
                        ),
                    )
                    .where(
                        ProductCollectionAssignment.store_id == store_id,
                        ProductCollectionAssignment.product_id == Product.id,
                        ProductCollectionAssignment.removed_at.is_(None),
                        Collection.slug == collection_slug,
                        Collection.status == "active",
                        Collection.deleted_at.is_(None),
                    )
                    .correlate(Product)
                )
            )
        if minimum_price is not None:
            statement = statement.where(prices.c.minimum_price >= minimum_price)
        if maximum_price is not None:
            statement = statement.where(prices.c.minimum_price <= maximum_price)
        if available_only:
            statement = statement.where(self._availability_exists(store_id, price_list_id))
        for attribute in attributes:
            column = getattr(ProductAttributeValue, attribute.field)
            statement = statement.where(
                exists(
                    select(ProductAttributeValue.id)
                    .where(
                        ProductAttributeValue.store_id == store_id,
                        ProductAttributeValue.product_id == Product.id,
                        ProductAttributeValue.attribute_definition_id == attribute.definition_id,
                        ProductAttributeValue.removed_at.is_(None),
                        column == attribute.value,
                    )
                    .correlate(Product)
                )
            )
        if sort == "newest":
            sort_column = Product.published_at
            if cursor:
                value = datetime.fromisoformat(cursor[0])
                statement = statement.where(
                    or_(
                        sort_column < value,
                        and_(sort_column == value, Product.id < cursor[1]),
                    )
                )
            ordering = (sort_column.desc(), Product.id.desc())
        elif sort == "name":
            sort_column = func.lower(Product.name)
            if cursor:
                statement = statement.where(
                    or_(
                        sort_column > cursor[0],
                        and_(sort_column == cursor[0], Product.id > cursor[1]),
                    )
                )
            ordering = (sort_column.asc(), Product.id.asc())
        elif sort == "price_desc":
            sort_column = prices.c.minimum_price
            if cursor:
                value = int(cursor[0])
                statement = statement.where(
                    or_(sort_column < value, and_(sort_column == value, Product.id > cursor[1]))
                )
            ordering = (sort_column.desc(), Product.id.asc())
        else:
            sort_column = prices.c.minimum_price
            if cursor:
                value = int(cursor[0])
                statement = statement.where(
                    or_(sort_column > value, and_(sort_column == value, Product.id > cursor[1]))
                )
            ordering = (sort_column.asc(), Product.id.asc())
        rows = await self.session.execute(
            statement.add_columns(sort_column.label("cursor_sort_value"))
            .order_by(*ordering)
            .limit(limit + 1)
        )
        result: list[tuple[Product, int, str]] = []
        for product, price, cursor_value in rows.all():
            if isinstance(cursor_value, datetime):
                serialized_cursor = cursor_value.isoformat()
            else:
                serialized_cursor = str(cursor_value)
            result.append((product, int(price), serialized_cursor))
        return result

    def _availability_exists(self, store_id: UUID, price_list_id: UUID):
        return exists(
            select(InventoryLevel.id)
            .join(
                InventoryLocation,
                and_(
                    InventoryLocation.store_id == InventoryLevel.store_id,
                    InventoryLocation.id == InventoryLevel.location_id,
                ),
            )
            .join(
                ProductVariant,
                and_(
                    ProductVariant.store_id == InventoryLevel.store_id,
                    ProductVariant.product_id == InventoryLevel.product_id,
                    ProductVariant.id == InventoryLevel.variant_id,
                ),
            )
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .where(
                InventoryLevel.store_id == store_id,
                InventoryLevel.product_id == Product.id,
                InventoryLocation.status == "active",
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
                or_(
                    InventoryLevel.allow_backorder.is_(True),
                    InventoryLevel.on_hand_quantity
                    - InventoryLevel.reserved_quantity
                    - InventoryLevel.safety_stock_quantity
                    > 0,
                ),
            )
            .correlate(Product)
        )

    async def product(
        self, store_id: UUID, price_list_id: UUID, slug: str
    ) -> tuple[Product, int] | None:
        statement, _prices = self._public_product_statement(store_id, price_list_id)
        row = (await self.session.execute(statement.where(Product.slug == slug))).one_or_none()
        return None if row is None else (row[0], int(row[1]))

    async def product_count_for_category(
        self, store_id: UUID, price_list_id: UUID, category_id: UUID
    ) -> int:
        public_products, _prices = self._public_product_statement(store_id, price_list_id)
        public_ids = public_products.with_only_columns(Product.id).subquery()
        return int(
            await self.session.scalar(
                select(func.count(ProductCategoryAssignment.id))
                .join(public_ids, public_ids.c.id == ProductCategoryAssignment.product_id)
                .where(
                    ProductCategoryAssignment.store_id == store_id,
                    ProductCategoryAssignment.category_id == category_id,
                    ProductCategoryAssignment.removed_at.is_(None),
                )
            )
            or 0
        )

    async def product_count_for_collection(
        self, store_id: UUID, price_list_id: UUID, collection_id: UUID
    ) -> int:
        public_products, _prices = self._public_product_statement(store_id, price_list_id)
        public_ids = public_products.with_only_columns(Product.id).subquery()
        return int(
            await self.session.scalar(
                select(func.count(ProductCollectionAssignment.id))
                .join(public_ids, public_ids.c.id == ProductCollectionAssignment.product_id)
                .where(
                    ProductCollectionAssignment.store_id == store_id,
                    ProductCollectionAssignment.collection_id == collection_id,
                    ProductCollectionAssignment.removed_at.is_(None),
                )
            )
            or 0
        )

    async def galleries(
        self, store_id: UUID, product_id: UUID
    ) -> tuple[
        list[tuple[ProductMediaAssignment, MediaAsset]],
        list[tuple[VariantMediaAssignment, MediaAsset]],
    ]:
        product_rows = await self.session.execute(
            select(ProductMediaAssignment, MediaAsset)
            .join(
                MediaAsset,
                and_(
                    MediaAsset.store_id == ProductMediaAssignment.store_id,
                    MediaAsset.id == ProductMediaAssignment.asset_id,
                ),
            )
            .where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.product_id == product_id,
                ProductMediaAssignment.removed_at.is_(None),
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
            )
            .order_by(ProductMediaAssignment.sort_position, ProductMediaAssignment.id)
        )
        variant_rows = await self.session.execute(
            select(VariantMediaAssignment, MediaAsset)
            .join(
                MediaAsset,
                and_(
                    MediaAsset.store_id == VariantMediaAssignment.store_id,
                    MediaAsset.id == VariantMediaAssignment.asset_id,
                ),
            )
            .join(
                ProductVariant,
                and_(
                    ProductVariant.store_id == VariantMediaAssignment.store_id,
                    ProductVariant.product_id == VariantMediaAssignment.product_id,
                    ProductVariant.id == VariantMediaAssignment.variant_id,
                ),
            )
            .where(
                VariantMediaAssignment.store_id == store_id,
                VariantMediaAssignment.product_id == product_id,
                VariantMediaAssignment.removed_at.is_(None),
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
            )
            .order_by(
                VariantMediaAssignment.variant_id,
                VariantMediaAssignment.sort_position,
                VariantMediaAssignment.id,
            )
        )
        return (
            [(row[0], row[1]) for row in product_rows.all()],
            [(row[0], row[1]) for row in variant_rows.all()],
        )

    async def variants(
        self, store_id: UUID, product_id: UUID, price_list_id: UUID
    ) -> list[tuple[ProductVariant, int]]:
        rows = await self.session.execute(
            select(ProductVariant, ProductVariantPrice.amount_minor)
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .where(
                ProductVariant.store_id == store_id,
                ProductVariant.product_id == product_id,
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
            )
            .order_by(ProductVariant.id)
        )
        return [(row[0], int(row[1])) for row in rows.all()]

    async def selections(
        self, store_id: UUID, product_id: UUID, variant_ids: set[UUID]
    ) -> list[tuple[ProductVariantValue, ProductOption, ProductOptionValue]]:
        if not variant_ids:
            return []
        rows = await self.session.execute(
            select(ProductVariantValue, ProductOption, ProductOptionValue)
            .join(
                ProductOption,
                and_(
                    ProductOption.store_id == ProductVariantValue.store_id,
                    ProductOption.product_id == ProductVariantValue.product_id,
                    ProductOption.id == ProductVariantValue.option_id,
                ),
            )
            .join(
                ProductOptionValue,
                and_(
                    ProductOptionValue.store_id == ProductVariantValue.store_id,
                    ProductOptionValue.product_id == ProductVariantValue.product_id,
                    ProductOptionValue.option_id == ProductVariantValue.option_id,
                    ProductOptionValue.id == ProductVariantValue.value_id,
                ),
            )
            .where(
                ProductVariantValue.store_id == store_id,
                ProductVariantValue.product_id == product_id,
                ProductVariantValue.variant_id.in_(variant_ids),
                ProductOption.status == "active",
                ProductOptionValue.status == "active",
            )
            .order_by(
                ProductVariantValue.variant_id,
                ProductOption.sort_position,
                ProductOption.id,
            )
        )
        return [(row[0], row[1], row[2]) for row in rows.all()]

    async def product_categories(
        self, store_id: UUID, product_id: UUID
    ) -> list[tuple[Category, str | None]]:
        parent = aliased(Category)
        rows = await self.session.execute(
            select(Category, parent.slug)
            .join(
                ProductCategoryAssignment,
                and_(
                    ProductCategoryAssignment.store_id == Category.store_id,
                    ProductCategoryAssignment.category_id == Category.id,
                ),
            )
            .outerjoin(
                parent,
                and_(
                    parent.store_id == Category.store_id,
                    parent.id == Category.parent_id,
                    parent.status == "active",
                    parent.deleted_at.is_(None),
                ),
            )
            .where(
                ProductCategoryAssignment.store_id == store_id,
                ProductCategoryAssignment.product_id == product_id,
                ProductCategoryAssignment.removed_at.is_(None),
                Category.status == "active",
                Category.deleted_at.is_(None),
            )
            .order_by(ProductCategoryAssignment.sort_position, Category.id)
        )
        return [(row[0], row[1]) for row in rows.all()]

    async def product_collections(self, store_id: UUID, product_id: UUID) -> list[Collection]:
        return list(
            await self.session.scalars(
                select(Collection)
                .join(
                    ProductCollectionAssignment,
                    and_(
                        ProductCollectionAssignment.store_id == Collection.store_id,
                        ProductCollectionAssignment.collection_id == Collection.id,
                    ),
                )
                .where(
                    ProductCollectionAssignment.store_id == store_id,
                    ProductCollectionAssignment.product_id == product_id,
                    ProductCollectionAssignment.removed_at.is_(None),
                    Collection.status == "active",
                    Collection.deleted_at.is_(None),
                )
                .order_by(ProductCollectionAssignment.sort_position, Collection.id)
            )
        )

    async def description(self, store_id: UUID, product_id: UUID) -> ProductDescription | None:
        return await self.session.get(ProductDescription, (store_id, product_id))

    async def attributes(
        self, store_id: UUID, product_id: UUID
    ) -> list[
        tuple[
            ProductAttributeValue,
            AttributeDefinition,
            AttributeChoice | None,
            CategoryAttributeAssignment,
        ]
    ]:
        rows = await self.session.execute(
            select(
                ProductAttributeValue,
                AttributeDefinition,
                AttributeChoice,
                CategoryAttributeAssignment,
            )
            .join(
                AttributeDefinition,
                and_(
                    AttributeDefinition.store_id == ProductAttributeValue.store_id,
                    AttributeDefinition.id == ProductAttributeValue.attribute_definition_id,
                ),
            )
            .outerjoin(
                AttributeChoice,
                and_(
                    AttributeChoice.store_id == ProductAttributeValue.store_id,
                    AttributeChoice.attribute_definition_id
                    == ProductAttributeValue.attribute_definition_id,
                    AttributeChoice.id == ProductAttributeValue.choice_id,
                ),
            )
            .join(
                CategoryAttributeAssignment,
                and_(
                    CategoryAttributeAssignment.store_id == ProductAttributeValue.store_id,
                    CategoryAttributeAssignment.attribute_definition_id
                    == ProductAttributeValue.attribute_definition_id,
                    CategoryAttributeAssignment.removed_at.is_(None),
                ),
            )
            .join(
                ProductCategoryAssignment,
                and_(
                    ProductCategoryAssignment.store_id == CategoryAttributeAssignment.store_id,
                    ProductCategoryAssignment.category_id
                    == CategoryAttributeAssignment.category_id,
                    ProductCategoryAssignment.product_id == ProductAttributeValue.product_id,
                    ProductCategoryAssignment.removed_at.is_(None),
                ),
            )
            .join(
                Category,
                and_(
                    Category.store_id == ProductCategoryAssignment.store_id,
                    Category.id == ProductCategoryAssignment.category_id,
                ),
            )
            .where(
                ProductAttributeValue.store_id == store_id,
                ProductAttributeValue.product_id == product_id,
                ProductAttributeValue.removed_at.is_(None),
                AttributeDefinition.status == "active",
                Category.status == "active",
                Category.deleted_at.is_(None),
                or_(ProductAttributeValue.choice_id.is_(None), AttributeChoice.status == "active"),
            )
            .order_by(
                CategoryAttributeAssignment.sort_position,
                AttributeDefinition.name,
                ProductAttributeValue.sort_position,
                ProductAttributeValue.id,
            )
        )
        return [(row[0], row[1], row[2], row[3]) for row in rows.all()]

    async def attribute_definition(self, store_id: UUID, code: str) -> AttributeDefinition | None:
        return await self.session.scalar(
            select(AttributeDefinition)
            .join(
                CategoryAttributeAssignment,
                and_(
                    CategoryAttributeAssignment.store_id == AttributeDefinition.store_id,
                    CategoryAttributeAssignment.attribute_definition_id == AttributeDefinition.id,
                ),
            )
            .join(
                Category,
                and_(
                    Category.store_id == CategoryAttributeAssignment.store_id,
                    Category.id == CategoryAttributeAssignment.category_id,
                ),
            )
            .where(
                AttributeDefinition.store_id == store_id,
                AttributeDefinition.code == code,
                AttributeDefinition.status == "active",
                CategoryAttributeAssignment.removed_at.is_(None),
                CategoryAttributeAssignment.filterable.is_(True),
                Category.status == "active",
                Category.deleted_at.is_(None),
            )
            .limit(1)
        )

    async def attribute_choice(
        self, store_id: UUID, definition_id: UUID, code: str
    ) -> AttributeChoice | None:
        return await self.session.scalar(
            select(AttributeChoice).where(
                AttributeChoice.store_id == store_id,
                AttributeChoice.attribute_definition_id == definition_id,
                AttributeChoice.code == code,
                AttributeChoice.status == "active",
            )
        )

    async def availability(
        self, store_id: UUID, variant_ids: set[UUID]
    ) -> dict[UUID, tuple[bool, bool]]:
        if not variant_ids:
            return {}
        available_expression = (
            InventoryLevel.on_hand_quantity
            - InventoryLevel.reserved_quantity
            - InventoryLevel.safety_stock_quantity
            > 0
        )
        rows = await self.session.execute(
            select(
                InventoryLevel.variant_id,
                func.bool_or(available_expression),
                func.bool_or(InventoryLevel.allow_backorder),
            )
            .join(
                InventoryLocation,
                and_(
                    InventoryLocation.store_id == InventoryLevel.store_id,
                    InventoryLocation.id == InventoryLevel.location_id,
                ),
            )
            .where(
                InventoryLevel.store_id == store_id,
                InventoryLevel.variant_id.in_(variant_ids),
                InventoryLocation.status == "active",
            )
            .group_by(InventoryLevel.variant_id)
        )
        return {row[0]: (bool(row[1]), bool(row[2])) for row in rows.all()}

    async def primary_media_for_products(
        self, store_id: UUID, product_ids: set[UUID]
    ) -> dict[UUID, tuple[ProductMediaAssignment, MediaAsset]]:
        if not product_ids:
            return {}
        rows = await self.session.execute(
            select(ProductMediaAssignment, MediaAsset)
            .join(
                MediaAsset,
                and_(
                    MediaAsset.store_id == ProductMediaAssignment.store_id,
                    MediaAsset.id == ProductMediaAssignment.asset_id,
                ),
            )
            .where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.product_id.in_(product_ids),
                ProductMediaAssignment.removed_at.is_(None),
                ProductMediaAssignment.is_primary.is_(True),
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
            )
        )
        return {row[0].product_id: (row[0], row[1]) for row in rows.all()}

    async def product_availability(
        self, store_id: UUID, price_list_id: UUID, product_ids: set[UUID]
    ) -> dict[UUID, tuple[bool, bool]]:
        if not product_ids:
            return {}
        available_expression = (
            InventoryLevel.on_hand_quantity
            - InventoryLevel.reserved_quantity
            - InventoryLevel.safety_stock_quantity
            > 0
        )
        rows = await self.session.execute(
            select(
                ProductVariant.product_id,
                func.bool_or(available_expression),
                func.bool_or(InventoryLevel.allow_backorder),
            )
            .join(
                InventoryLevel,
                and_(
                    InventoryLevel.store_id == ProductVariant.store_id,
                    InventoryLevel.product_id == ProductVariant.product_id,
                    InventoryLevel.variant_id == ProductVariant.id,
                ),
            )
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .join(
                InventoryLocation,
                and_(
                    InventoryLocation.store_id == InventoryLevel.store_id,
                    InventoryLocation.id == InventoryLevel.location_id,
                ),
            )
            .where(
                ProductVariant.store_id == store_id,
                ProductVariant.product_id.in_(product_ids),
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
                InventoryLocation.status == "active",
            )
            .group_by(ProductVariant.product_id)
        )
        return {row[0]: (bool(row[1]), bool(row[2])) for row in rows.all()}

    async def related_products(
        self,
        store_id: UUID,
        price_list_id: UUID,
        product_id: UUID,
        category_ids: set[UUID],
        collection_ids: set[UUID],
        attribute_ids: set[UUID],
        limit: int,
    ) -> list[tuple[Product, int]]:
        statement, _prices = self._public_product_statement(store_id, price_list_id)
        category_score = literal(0)
        collection_score = literal(0)
        attribute_score = literal(0)
        if category_ids:
            category_score = (
                select(func.count(ProductCategoryAssignment.id))
                .where(
                    ProductCategoryAssignment.store_id == store_id,
                    ProductCategoryAssignment.product_id == Product.id,
                    ProductCategoryAssignment.category_id.in_(category_ids),
                    ProductCategoryAssignment.removed_at.is_(None),
                )
                .correlate(Product)
                .scalar_subquery()
            )
        if collection_ids:
            collection_score = (
                select(func.count(ProductCollectionAssignment.id))
                .where(
                    ProductCollectionAssignment.store_id == store_id,
                    ProductCollectionAssignment.product_id == Product.id,
                    ProductCollectionAssignment.collection_id.in_(collection_ids),
                    ProductCollectionAssignment.removed_at.is_(None),
                )
                .correlate(Product)
                .scalar_subquery()
            )
        if attribute_ids:
            attribute_score = (
                select(func.count(func.distinct(ProductAttributeValue.attribute_definition_id)))
                .where(
                    ProductAttributeValue.store_id == store_id,
                    ProductAttributeValue.product_id == Product.id,
                    ProductAttributeValue.attribute_definition_id.in_(attribute_ids),
                    ProductAttributeValue.removed_at.is_(None),
                )
                .correlate(Product)
                .scalar_subquery()
            )
        rows = await self.session.execute(
            statement.where(Product.id != product_id)
            .order_by(
                category_score.desc(),
                collection_score.desc(),
                attribute_score.desc(),
                Product.id.asc(),
            )
            .limit(limit)
        )
        return [(row[0], int(row[1])) for row in rows.all()]

    async def public_media_asset(
        self, store_id: UUID, price_list_id: UUID, asset_id: UUID
    ) -> MediaAsset | None:
        sellable_product = exists(
            select(ProductVariant.id)
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .where(
                ProductVariant.store_id == store_id,
                ProductVariant.product_id == Product.id,
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
            )
            .correlate(Product)
        )
        product_use = exists(
            select(ProductMediaAssignment.id)
            .join(
                Product,
                and_(
                    Product.store_id == ProductMediaAssignment.store_id,
                    Product.id == ProductMediaAssignment.product_id,
                ),
            )
            .where(
                ProductMediaAssignment.store_id == store_id,
                ProductMediaAssignment.asset_id == asset_id,
                ProductMediaAssignment.removed_at.is_(None),
                Product.status == "active",
                Product.deleted_at.is_(None),
                Product.published_at.is_not(None),
                self._primary_exists(store_id),
                sellable_product,
            )
        )
        variant_use = exists(
            select(VariantMediaAssignment.id)
            .join(
                Product,
                and_(
                    Product.store_id == VariantMediaAssignment.store_id,
                    Product.id == VariantMediaAssignment.product_id,
                ),
            )
            .join(
                ProductVariant,
                and_(
                    ProductVariant.store_id == VariantMediaAssignment.store_id,
                    ProductVariant.product_id == VariantMediaAssignment.product_id,
                    ProductVariant.id == VariantMediaAssignment.variant_id,
                ),
            )
            .join(
                ProductVariantPrice,
                and_(
                    ProductVariantPrice.store_id == ProductVariant.store_id,
                    ProductVariantPrice.product_id == ProductVariant.product_id,
                    ProductVariantPrice.product_variant_id == ProductVariant.id,
                ),
            )
            .where(
                VariantMediaAssignment.store_id == store_id,
                VariantMediaAssignment.asset_id == asset_id,
                VariantMediaAssignment.removed_at.is_(None),
                Product.status == "active",
                Product.deleted_at.is_(None),
                Product.published_at.is_not(None),
                self._primary_exists(store_id),
                ProductVariant.status == "active",
                ProductVariant.deleted_at.is_(None),
                ProductVariantPrice.price_list_id == price_list_id,
                ProductVariantPrice.amount_minor > 0,
            )
        )
        return await self.session.scalar(
            select(MediaAsset).where(
                MediaAsset.store_id == store_id,
                MediaAsset.id == asset_id,
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
                or_(product_use, variant_use),
            )
        )
