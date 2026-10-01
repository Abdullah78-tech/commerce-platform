"""Store-scoped persistence and authoritative reference checks for storefront drafts."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import String, and_, cast, exists, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.collection import Collection
from app.models.media import MediaAsset, ProductMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.storefront_configuration import (
    StorefrontConfiguration,
    StorefrontConfigurationRevision,
)


@dataclass(frozen=True, slots=True)
class PublishedConfigurationRow:
    branding: dict[str, object]
    theme: dict[str, object]
    navigation: dict[str, object]
    homepage: list[object]


@dataclass(frozen=True, slots=True)
class ResourcePage[T]:
    rows: list[T]
    has_more: bool


def _search_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class StorefrontConfigurationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def store(self, store_id: UUID) -> Store | None:
        return await self.session.scalar(
            select(Store).where(
                Store.id == store_id,
                Store.deleted_at.is_(None),
            )
        )

    async def configuration(
        self, store_id: UUID, *, lock: bool = False
    ) -> StorefrontConfiguration | None:
        statement = select(StorefrontConfiguration).where(
            StorefrontConfiguration.store_id == store_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def revision(
        self, store_id: UUID, revision_id: UUID
    ) -> StorefrontConfigurationRevision | None:
        return await self.session.scalar(
            select(StorefrontConfigurationRevision).where(
                StorefrontConfigurationRevision.store_id == store_id,
                StorefrontConfigurationRevision.id == revision_id,
            )
        )

    async def media(self, store_id: UUID, identifiers: set[UUID]) -> dict[UUID, MediaAsset]:
        if not identifiers:
            return {}
        rows = await self.session.scalars(
            select(MediaAsset).where(
                MediaAsset.store_id == store_id,
                MediaAsset.id.in_(identifiers),
                MediaAsset.status == "ready",
                MediaAsset.archived_at.is_(None),
                MediaAsset.mime_type.in_(("image/jpeg", "image/png", "image/webp")),
                MediaAsset.width.between(1, 4096),
                MediaAsset.height.between(1, 4096),
            )
        )
        return {row.id: row for row in rows}

    async def available_media_page(
        self,
        store_id: UUID,
        *,
        limit: int,
        search: str,
        after_id: UUID | None,
    ) -> ResourcePage[MediaAsset]:
        statement = select(MediaAsset).where(
            MediaAsset.store_id == store_id,
            MediaAsset.status == "ready",
            MediaAsset.archived_at.is_(None),
            MediaAsset.mime_type.in_(("image/jpeg", "image/png", "image/webp")),
            MediaAsset.width.between(1, 4096),
            MediaAsset.height.between(1, 4096),
        )
        if search:
            pattern = _search_pattern(search)
            statement = statement.where(
                or_(
                    cast(MediaAsset.id, String).ilike(pattern, escape="\\"),
                    MediaAsset.mime_type.ilike(pattern, escape="\\"),
                )
            )
        if after_id is not None:
            statement = statement.where(MediaAsset.id > after_id)
        rows = list(await self.session.scalars(statement.order_by(MediaAsset.id).limit(limit + 1)))
        return ResourcePage(rows=rows[:limit], has_more=len(rows) > limit)

    async def categories(self, store_id: UUID, identifiers: set[UUID]) -> dict[UUID, Category]:
        if not identifiers:
            return {}
        rows = await self.session.scalars(
            select(Category).where(
                Category.store_id == store_id,
                Category.id.in_(identifiers),
                Category.status == "active",
                Category.deleted_at.is_(None),
            )
        )
        return {row.id: row for row in rows}

    async def available_categories_page(
        self,
        store_id: UUID,
        *,
        limit: int,
        search: str,
        after: tuple[str, UUID] | None,
    ) -> ResourcePage[Category]:
        statement = select(Category).where(
            Category.store_id == store_id,
            Category.status == "active",
            Category.deleted_at.is_(None),
        )
        if search:
            pattern = _search_pattern(search)
            statement = statement.where(
                or_(
                    Category.name.ilike(pattern, escape="\\"),
                    Category.slug.ilike(pattern, escape="\\"),
                )
            )
        if after is not None:
            name, identifier = after
            statement = statement.where(
                or_(Category.name > name, and_(Category.name == name, Category.id > identifier))
            )
        rows = list(
            await self.session.scalars(
                statement.order_by(Category.name, Category.id).limit(limit + 1)
            )
        )
        return ResourcePage(rows=rows[:limit], has_more=len(rows) > limit)

    async def collections(self, store_id: UUID, identifiers: set[UUID]) -> dict[UUID, Collection]:
        if not identifiers:
            return {}
        rows = await self.session.scalars(
            select(Collection).where(
                Collection.store_id == store_id,
                Collection.id.in_(identifiers),
                Collection.status == "active",
                Collection.deleted_at.is_(None),
            )
        )
        return {row.id: row for row in rows}

    async def available_collections_page(
        self,
        store_id: UUID,
        *,
        limit: int,
        search: str,
        after: tuple[str, UUID] | None,
    ) -> ResourcePage[Collection]:
        statement = select(Collection).where(
            Collection.store_id == store_id,
            Collection.status == "active",
            Collection.deleted_at.is_(None),
        )
        if search:
            pattern = _search_pattern(search)
            statement = statement.where(
                or_(
                    Collection.name.ilike(pattern, escape="\\"),
                    Collection.slug.ilike(pattern, escape="\\"),
                )
            )
        if after is not None:
            name, identifier = after
            statement = statement.where(
                or_(
                    Collection.name > name,
                    and_(Collection.name == name, Collection.id > identifier),
                )
            )
        rows = list(
            await self.session.scalars(
                statement.order_by(Collection.name, Collection.id).limit(limit + 1)
            )
        )
        return ResourcePage(rows=rows[:limit], has_more=len(rows) > limit)

    async def products(self, store_id: UUID, identifiers: set[UUID]) -> dict[UUID, Product]:
        if not identifiers:
            return {}
        default_price_list = (
            select(PriceList.id)
            .join(
                StoreCurrencySettings,
                and_(
                    StoreCurrencySettings.store_id == PriceList.store_id,
                    StoreCurrencySettings.default_currency_code == PriceList.currency_code,
                ),
            )
            .where(
                PriceList.store_id == store_id,
                PriceList.is_default.is_(True),
                PriceList.status == "active",
                PriceList.archived_at.is_(None),
            )
            .scalar_subquery()
        )
        priced_variant = exists(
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
                ProductVariantPrice.price_list_id == default_price_list,
                ProductVariantPrice.amount_minor > 0,
            )
            .correlate(Product)
        )
        ready_primary_media = exists(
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
                MediaAsset.mime_type.in_(("image/jpeg", "image/png", "image/webp")),
                MediaAsset.width.between(1, 4096),
                MediaAsset.height.between(1, 4096),
            )
            .correlate(Product)
        )
        rows = await self.session.scalars(
            select(Product).where(
                Product.store_id == store_id,
                Product.id.in_(identifiers),
                Product.status == "active",
                Product.deleted_at.is_(None),
                Product.published_at.is_not(None),
                priced_variant,
                ready_primary_media,
            )
        )
        return {row.id: row for row in rows}

    async def available_products_page(
        self,
        store_id: UUID,
        *,
        limit: int,
        search: str,
        after: tuple[str, UUID] | None,
    ) -> ResourcePage[Product]:
        default_price_list = (
            select(PriceList.id)
            .join(
                StoreCurrencySettings,
                and_(
                    StoreCurrencySettings.store_id == PriceList.store_id,
                    StoreCurrencySettings.default_currency_code == PriceList.currency_code,
                ),
            )
            .where(
                PriceList.store_id == store_id,
                PriceList.is_default.is_(True),
                PriceList.status == "active",
                PriceList.archived_at.is_(None),
            )
            .scalar_subquery()
        )
        priced_variant = exists(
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
                ProductVariantPrice.price_list_id == default_price_list,
                ProductVariantPrice.amount_minor > 0,
            )
            .correlate(Product)
        )
        ready_primary_media = exists(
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
                MediaAsset.mime_type.in_(("image/jpeg", "image/png", "image/webp")),
                MediaAsset.width.between(1, 4096),
                MediaAsset.height.between(1, 4096),
            )
            .correlate(Product)
        )
        statement = select(Product).where(
            Product.store_id == store_id,
            Product.status == "active",
            Product.deleted_at.is_(None),
            Product.published_at.is_not(None),
            priced_variant,
            ready_primary_media,
        )
        if search:
            pattern = _search_pattern(search)
            statement = statement.where(
                or_(
                    Product.name.ilike(pattern, escape="\\"),
                    Product.slug.ilike(pattern, escape="\\"),
                )
            )
        if after is not None:
            name, identifier = after
            statement = statement.where(
                or_(Product.name > name, and_(Product.name == name, Product.id > identifier))
            )
        rows = list(
            await self.session.scalars(
                statement.order_by(Product.name, Product.id).limit(limit + 1)
            )
        )
        return ResourcePage(rows=rows[:limit], has_more=len(rows) > limit)

    async def published(self, store_id: UUID) -> PublishedConfigurationRow | None:
        row = (
            (
                await self.session.execute(
                    text(
                        "SELECT branding, theme, navigation, homepage "
                        "FROM storefront_published_configurations WHERE store_id = :store_id"
                    ),
                    {"store_id": store_id},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        return PublishedConfigurationRow(
            branding=dict(row["branding"]),
            theme=dict(row["theme"]),
            navigation=dict(row["navigation"]),
            homepage=list(row["homepage"]),
        )

    def add(self, instance: object) -> None:
        self.session.add(instance)

    def add_all(self, instances: list[object]) -> None:
        self.session.add_all(instances)
