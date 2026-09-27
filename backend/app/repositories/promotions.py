"""Store-scoped promotion persistence and authoritative preview reads."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.collection import Collection
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.promotion import Promotion, PromotionScopeAssignment
from app.models.store_currency_settings import StoreCurrencySettings


@dataclass(frozen=True, slots=True)
class AuthoritativePreviewLine:
    variant_id: UUID
    product_id: UUID
    unit_price_minor: int
    category_ids: frozenset[UUID]
    collection_ids: frozenset[UUID]


class PromotionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def promotion(
        self, store_id: UUID, promotion_id: UUID, *, lock: bool = False
    ) -> Promotion | None:
        statement = select(Promotion).where(
            Promotion.store_id == store_id, Promotion.id == promotion_id
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def promotions(
        self,
        store_id: UUID,
        *,
        cursor: UUID | None,
        limit: int,
        search: str | None,
        status: str | None,
        promotion_type: str | None,
    ) -> list[Promotion]:
        statement = select(Promotion).where(Promotion.store_id == store_id)
        if cursor is not None:
            statement = statement.where(Promotion.id > cursor)
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped}%"
            statement = statement.where(
                or_(
                    Promotion.name.ilike(pattern, escape="\\"),
                    Promotion.coupon_code == search.upper(),
                )
            )
        if status is not None:
            statement = statement.where(Promotion.status == status)
        if promotion_type is not None:
            statement = statement.where(Promotion.promotion_type == promotion_type)
        return list(await self.session.scalars(statement.order_by(Promotion.id).limit(limit + 1)))

    async def active_promotions(
        self, store_id: UUID, *, evaluated_at: datetime, coupon_codes: set[str]
    ) -> list[Promotion]:
        coupon_condition = Promotion.coupon_code.is_(None)
        if coupon_codes:
            coupon_condition = or_(coupon_condition, Promotion.coupon_code.in_(coupon_codes))
        statement = select(Promotion).where(
            Promotion.store_id == store_id,
            Promotion.status == "active",
            Promotion.starts_at <= evaluated_at,
            or_(Promotion.ends_at.is_(None), Promotion.ends_at > evaluated_at),
            coupon_condition,
        )
        return list(
            await self.session.scalars(
                statement.order_by(Promotion.priority.desc(), Promotion.id.asc())
            )
        )

    async def current_scopes(
        self, store_id: UUID, promotion_ids: set[UUID]
    ) -> list[PromotionScopeAssignment]:
        if not promotion_ids:
            return []
        return list(
            await self.session.scalars(
                select(PromotionScopeAssignment)
                .where(
                    PromotionScopeAssignment.store_id == store_id,
                    PromotionScopeAssignment.promotion_id.in_(promotion_ids),
                    PromotionScopeAssignment.removed_at.is_(None),
                )
                .order_by(
                    PromotionScopeAssignment.promotion_id,
                    PromotionScopeAssignment.scope_role,
                    PromotionScopeAssignment.scope_type,
                    PromotionScopeAssignment.id,
                )
            )
        )

    async def product_ids(self, store_id: UUID, ids: set[UUID]) -> set[UUID]:
        if not ids:
            return set()
        return set(
            await self.session.scalars(
                select(Product.id).where(
                    Product.store_id == store_id,
                    Product.id.in_(ids),
                    Product.deleted_at.is_(None),
                )
            )
        )

    async def variant_products(self, store_id: UUID, ids: set[UUID]) -> dict[UUID, UUID]:
        if not ids:
            return {}
        rows = await self.session.execute(
            select(ProductVariant.id, ProductVariant.product_id).where(
                ProductVariant.store_id == store_id,
                ProductVariant.id.in_(ids),
                ProductVariant.deleted_at.is_(None),
            )
        )
        return dict(rows.tuples().all())

    async def category_ids(self, store_id: UUID, ids: set[UUID]) -> set[UUID]:
        if not ids:
            return set()
        return set(
            await self.session.scalars(
                select(Category.id).where(
                    Category.store_id == store_id,
                    Category.id.in_(ids),
                    Category.deleted_at.is_(None),
                )
            )
        )

    async def collection_ids(self, store_id: UUID, ids: set[UUID]) -> set[UUID]:
        if not ids:
            return set()
        return set(
            await self.session.scalars(
                select(Collection.id).where(
                    Collection.store_id == store_id,
                    Collection.id.in_(ids),
                    Collection.deleted_at.is_(None),
                )
            )
        )

    async def authoritative_lines(
        self, store_id: UUID, variant_ids: set[UUID]
    ) -> tuple[str, dict[UUID, AuthoritativePreviewLine]]:
        settings = await self.session.get(StoreCurrencySettings, store_id)
        if settings is None:
            raise LookupError("store_currency_not_configured")
        price_list = await self.session.scalar(
            select(PriceList).where(
                PriceList.store_id == store_id,
                PriceList.is_default.is_(True),
                PriceList.status == "active",
                PriceList.archived_at.is_(None),
                PriceList.currency_code == settings.default_currency_code,
            )
        )
        if price_list is None:
            raise LookupError("default_price_list_not_found")
        rows = (
            (
                await self.session.execute(
                    select(
                        ProductVariant.id,
                        ProductVariant.product_id,
                        ProductVariantPrice.amount_minor,
                    )
                    .join(
                        Product,
                        and_(
                            Product.store_id == ProductVariant.store_id,
                            Product.id == ProductVariant.product_id,
                        ),
                    )
                    .join(
                        ProductVariantPrice,
                        and_(
                            ProductVariantPrice.store_id == ProductVariant.store_id,
                            ProductVariantPrice.product_id == ProductVariant.product_id,
                            ProductVariantPrice.product_variant_id == ProductVariant.id,
                            ProductVariantPrice.price_list_id == price_list.id,
                        ),
                    )
                    .where(
                        ProductVariant.store_id == store_id,
                        ProductVariant.id.in_(variant_ids),
                        ProductVariant.status == "active",
                        ProductVariant.deleted_at.is_(None),
                        Product.status == "active",
                        Product.deleted_at.is_(None),
                    )
                    .order_by(ProductVariant.id)
                )
            )
            .tuples()
            .all()
        )
        product_ids = {row[1] for row in rows}
        categories: dict[UUID, set[UUID]] = {product_id: set() for product_id in product_ids}
        collections: dict[UUID, set[UUID]] = {product_id: set() for product_id in product_ids}
        if product_ids:
            category_rows = await self.session.execute(
                select(ProductCategoryAssignment.product_id, ProductCategoryAssignment.category_id)
                .where(
                    ProductCategoryAssignment.store_id == store_id,
                    ProductCategoryAssignment.product_id.in_(product_ids),
                    ProductCategoryAssignment.removed_at.is_(None),
                )
                .order_by(
                    ProductCategoryAssignment.product_id,
                    ProductCategoryAssignment.category_id,
                )
            )
            for product_id, category_id in category_rows.tuples():
                categories[product_id].add(category_id)
            collection_rows = await self.session.execute(
                select(
                    ProductCollectionAssignment.product_id,
                    ProductCollectionAssignment.collection_id,
                )
                .where(
                    ProductCollectionAssignment.store_id == store_id,
                    ProductCollectionAssignment.product_id.in_(product_ids),
                    ProductCollectionAssignment.removed_at.is_(None),
                )
                .order_by(
                    ProductCollectionAssignment.product_id,
                    ProductCollectionAssignment.collection_id,
                )
            )
            for product_id, collection_id in collection_rows.tuples():
                collections[product_id].add(collection_id)
        return settings.default_currency_code, {
            variant_id: AuthoritativePreviewLine(
                variant_id=variant_id,
                product_id=product_id,
                unit_price_minor=amount_minor,
                category_ids=frozenset(categories[product_id]),
                collection_ids=frozenset(collections[product_id]),
            )
            for variant_id, product_id, amount_minor in rows
        }

    async def currency_settings(self, store_id: UUID) -> StoreCurrencySettings | None:
        return await self.session.get(StoreCurrencySettings, store_id)

    def add(self, instance: object) -> None:
        self.session.add(instance)
