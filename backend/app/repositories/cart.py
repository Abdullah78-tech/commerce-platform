"""Store-scoped persistence and authoritative reads for anonymous carts."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cart import (
    Cart,
    CartEvent,
    CartIdempotencyRecord,
    CartItem,
    InventoryReservation,
)
from app.models.inventory import InventoryLevel, InventoryLocation
from app.models.media import MediaAsset, ProductMediaAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.product_variant_value import ProductVariantValue


@dataclass(frozen=True, slots=True)
class AuthoritativeCartProduct:
    id: UUID
    name: str
    slug: str


@dataclass(frozen=True, slots=True)
class AuthoritativeCartVariantDetails:
    id: UUID
    minimum_quantity: Decimal
    quantity_step: Decimal
    quantity_scale: int


@dataclass(frozen=True, slots=True)
class AuthoritativeCartMedia:
    id: UUID
    storage_key: str
    byte_size: int | None
    checksum_sha256: str | None
    mime_type: str | None
    width: int | None
    height: int | None


@dataclass(frozen=True, slots=True)
class AuthoritativeCartVariant:
    product: AuthoritativeCartProduct
    variant: AuthoritativeCartVariantDetails
    price_minor: int
    currency_code: str
    media: AuthoritativeCartMedia
    media_alt: str


@dataclass(frozen=True, slots=True)
class CartPromotion:
    id: UUID
    promotion_type: str
    priority: int
    stackable: bool
    eligibility_mode: str
    reward_scope_mode: str
    currency_code: str
    percentage_basis_points: int | None
    fixed_amount_minor: int | None
    buy_quantity: int | None
    get_quantity: int | None
    minimum_qualifying_quantity: int
    minimum_subtotal_minor: int
    maximum_discounted_units: int | None
    maximum_discount_amount_minor: int | None
    coupon_code: str | None


@dataclass(frozen=True, slots=True)
class CartPromotionScope:
    promotion_id: UUID
    scope_role: str
    scope_type: str
    product_id: UUID | None
    variant_id: UUID | None
    category_id: UUID | None
    collection_id: UUID | None


@dataclass(frozen=True, slots=True)
class CartPromotionLine:
    variant_id: UUID
    product_id: UUID
    category_ids: frozenset[UUID]
    collection_ids: frozenset[UUID]


@dataclass(frozen=True, slots=True)
class InventoryCandidate:
    level_id: UUID
    location_id: UUID
    product_id: UUID
    variant_id: UUID
    on_hand_quantity: int
    reserved_quantity: int
    safety_stock_quantity: int
    allow_backorder: bool
    fulfillment_priority: int

    @property
    def physical_available(self) -> int:
        return max(self.on_hand_quantity - self.reserved_quantity - self.safety_stock_quantity, 0)


@dataclass(frozen=True, slots=True)
class DueReservation:
    store_id: UUID
    cart_id: UUID
    reservation_id: UUID
    variant_id: UUID
    inventory_level_id: UUID


class CartRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def database_now(self) -> datetime:
        value = await self.session.scalar(select(sa.func.clock_timestamp()))
        if value is None:
            raise RuntimeError("Database clock is unavailable")
        return value

    async def add_event(
        self,
        *,
        store_id: UUID,
        cart_id: UUID,
        event_type: str,
        details: dict[str, object],
    ) -> None:
        await self.session.execute(
            sa.insert(CartEvent)
            .inline()
            .values(
                store_id=store_id,
                cart_id=cart_id,
                event_type=event_type,
                details=details,
            )
        )

    async def current_cart(self, store_id: UUID, token_digest: str, *, lock: bool) -> Cart | None:
        statement = select(Cart).where(Cart.store_id == store_id, Cart.token_digest == token_digest)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def cart_by_id(self, store_id: UUID, cart_id: UUID, *, lock: bool = False) -> Cart | None:
        statement = select(Cart).where(Cart.store_id == store_id, Cart.id == cart_id)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def active_items(self, store_id: UUID, cart_id: UUID) -> list[CartItem]:
        return list(
            await self.session.scalars(
                select(CartItem)
                .where(
                    CartItem.store_id == store_id,
                    CartItem.cart_id == cart_id,
                    CartItem.status == "active",
                )
                .order_by(CartItem.id)
            )
        )

    async def item(
        self, store_id: UUID, cart_id: UUID, item_id: UUID, *, lock: bool = False
    ) -> CartItem | None:
        statement = select(CartItem).where(
            CartItem.store_id == store_id,
            CartItem.cart_id == cart_id,
            CartItem.id == item_id,
            CartItem.status == "active",
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def item_for_variant(
        self, store_id: UUID, cart_id: UUID, variant_id: UUID, *, lock: bool = False
    ) -> CartItem | None:
        statement = select(CartItem).where(
            CartItem.store_id == store_id,
            CartItem.cart_id == cart_id,
            CartItem.variant_id == variant_id,
            CartItem.status == "active",
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def active_reservations(
        self, store_id: UUID, cart_id: UUID, item_id: UUID | None = None, *, lock: bool = False
    ) -> list[InventoryReservation]:
        statement = select(InventoryReservation).where(
            InventoryReservation.store_id == store_id,
            InventoryReservation.cart_id == cart_id,
            InventoryReservation.status == "active",
        )
        if item_id is not None:
            statement = statement.where(InventoryReservation.cart_item_id == item_id)
        statement = statement.order_by(
            InventoryReservation.variant_id,
            InventoryReservation.inventory_level_id,
            InventoryReservation.id,
        )
        if lock:
            statement = statement.with_for_update()
        return list(await self.session.scalars(statement))

    async def due_reservations(
        self, now: datetime, limit: int, store_id: UUID | None = None
    ) -> list[DueReservation]:
        statement = select(
            InventoryReservation.store_id,
            InventoryReservation.cart_id,
            InventoryReservation.id,
            InventoryReservation.variant_id,
            InventoryReservation.inventory_level_id,
        ).where(
            InventoryReservation.status == "active",
            InventoryReservation.expires_at <= now,
        )
        if store_id is not None:
            statement = statement.where(InventoryReservation.store_id == store_id)
        rows = await self.session.execute(
            statement.order_by(
                InventoryReservation.store_id,
                InventoryReservation.variant_id,
                InventoryReservation.inventory_level_id,
                InventoryReservation.id,
            ).limit(limit)
        )
        return [DueReservation(*row) for row in rows.tuples()]

    async def reservation(
        self, store_id: UUID, reservation_id: UUID, *, lock: bool = False
    ) -> InventoryReservation | None:
        statement = select(InventoryReservation).where(
            InventoryReservation.store_id == store_id,
            InventoryReservation.id == reservation_id,
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def expired_active_carts(
        self, now: datetime, limit: int, store_id: UUID | None = None
    ) -> list[Cart]:
        statement = select(Cart).where(Cart.status == "active", Cart.expires_at <= now)
        if store_id is not None:
            statement = statement.where(Cart.store_id == store_id)
        return list(
            await self.session.scalars(
                statement.order_by(Cart.store_id, Cart.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )

    async def authoritative_variant(
        self, store_id: UUID, variant_id: UUID
    ) -> AuthoritativeCartVariant | None:
        if not await self.lock_variant(store_id, variant_id):
            return None
        currency_code = await self.currency_code(store_id)
        if currency_code is None:
            return None
        price_list_id = await self.session.scalar(
            select(PriceList.id).where(
                PriceList.store_id == store_id,
                PriceList.is_default.is_(True),
                PriceList.status == "active",
                PriceList.archived_at.is_(None),
                PriceList.currency_code == currency_code,
            )
        )
        if price_list_id is None:
            return None
        row = (
            await self.session.execute(
                select(
                    Product.id,
                    Product.name,
                    Product.slug,
                    ProductVariant.id,
                    ProductVariant.minimum_quantity,
                    ProductVariant.quantity_step,
                    ProductVariant.quantity_scale,
                    ProductVariantPrice.amount_minor,
                    MediaAsset.id,
                    MediaAsset.storage_key,
                    MediaAsset.byte_size,
                    MediaAsset.checksum_sha256,
                    MediaAsset.mime_type,
                    MediaAsset.width,
                    MediaAsset.height,
                    ProductMediaAssignment.alt_text,
                )
                .join(
                    ProductVariant,
                    and_(
                        ProductVariant.store_id == Product.store_id,
                        ProductVariant.product_id == Product.id,
                    ),
                )
                .join(
                    ProductVariantPrice,
                    and_(
                        ProductVariantPrice.store_id == ProductVariant.store_id,
                        ProductVariantPrice.product_id == ProductVariant.product_id,
                        ProductVariantPrice.product_variant_id == ProductVariant.id,
                        ProductVariantPrice.price_list_id == price_list_id,
                    ),
                )
                .join(
                    ProductMediaAssignment,
                    and_(
                        ProductMediaAssignment.store_id == Product.store_id,
                        ProductMediaAssignment.product_id == Product.id,
                        ProductMediaAssignment.removed_at.is_(None),
                        ProductMediaAssignment.is_primary.is_(True),
                    ),
                )
                .join(
                    MediaAsset,
                    and_(
                        MediaAsset.store_id == ProductMediaAssignment.store_id,
                        MediaAsset.id == ProductMediaAssignment.asset_id,
                    ),
                )
                .where(
                    Product.store_id == store_id,
                    ProductVariant.id == variant_id,
                    Product.status == "active",
                    Product.deleted_at.is_(None),
                    Product.published_at.is_not(None),
                    ProductVariant.status == "active",
                    ProductVariant.deleted_at.is_(None),
                    ProductVariantPrice.amount_minor > 0,
                    MediaAsset.status == "ready",
                    MediaAsset.archived_at.is_(None),
                    MediaAsset.mime_type.in_(("image/jpeg", "image/png", "image/webp")),
                )
            )
        ).one_or_none()
        if row is None:
            return None
        (
            product_id,
            product_name,
            product_slug,
            selected_variant_id,
            minimum_quantity,
            quantity_step,
            quantity_scale,
            amount_minor,
            media_id,
            storage_key,
            byte_size,
            checksum_sha256,
            mime_type,
            width,
            height,
            alt_text,
        ) = row
        return AuthoritativeCartVariant(
            product=AuthoritativeCartProduct(
                id=product_id,
                name=product_name,
                slug=product_slug,
            ),
            variant=AuthoritativeCartVariantDetails(
                id=selected_variant_id,
                minimum_quantity=minimum_quantity,
                quantity_step=quantity_step,
                quantity_scale=quantity_scale,
            ),
            price_minor=amount_minor,
            currency_code=currency_code,
            media=AuthoritativeCartMedia(
                id=media_id,
                storage_key=storage_key,
                byte_size=byte_size,
                checksum_sha256=checksum_sha256,
                mime_type=mime_type,
                width=width,
                height=height,
            ),
            media_alt=alt_text,
        )

    async def currency_code(self, store_id: UUID) -> str | None:
        return await self.session.scalar(
            sa.text(
                "SELECT default_currency_code FROM store_currency_settings "
                "WHERE store_id = :store_id"
            ),
            {"store_id": store_id},
        )

    async def active_promotions(
        self, store_id: UUID, evaluated_at: datetime, coupon_codes: set[str]
    ) -> list[CartPromotion]:
        rows = await self.session.execute(
            sa.text("""
                SELECT id, promotion_type, priority, stackable, eligibility_mode,
                       reward_scope_mode, currency_code, percentage_basis_points,
                       fixed_amount_minor, buy_quantity, get_quantity,
                       minimum_qualifying_quantity, minimum_subtotal_minor,
                       maximum_discounted_units, maximum_discount_amount_minor,
                       coupon_code
                FROM cart_active_promotions
                WHERE store_id = :store_id
                  AND starts_at <= :evaluated_at
                  AND (ends_at IS NULL OR ends_at > :evaluated_at)
                  AND (
                      coupon_code IS NULL
                      OR coupon_code = ANY(CAST(:coupon_codes AS varchar[]))
                  )
                ORDER BY priority DESC, id ASC
                """),
            {
                "store_id": store_id,
                "evaluated_at": evaluated_at,
                "coupon_codes": sorted(coupon_codes),
            },
        )
        return [CartPromotion(*row) for row in rows.tuples()]

    async def current_promotion_scopes(
        self, store_id: UUID, promotion_ids: set[UUID]
    ) -> list[CartPromotionScope]:
        if not promotion_ids:
            return []
        rows = await self.session.execute(
            sa.text("""
                SELECT promotion_id, scope_role, scope_type, product_id, variant_id,
                       category_id, collection_id
                FROM cart_current_promotion_scopes
                WHERE store_id = :store_id
                  AND promotion_id = ANY(CAST(:promotion_ids AS uuid[]))
                ORDER BY promotion_id, scope_role, scope_type, id
                """),
            {
                "store_id": store_id,
                "promotion_ids": sorted(promotion_ids, key=lambda value: value.int),
            },
        )
        return [CartPromotionScope(*row) for row in rows.tuples()]

    async def promotion_lines(
        self, store_id: UUID, variant_products: dict[UUID, UUID]
    ) -> dict[UUID, CartPromotionLine]:
        product_ids = set(variant_products.values())
        categories: dict[UUID, set[UUID]] = {product_id: set() for product_id in product_ids}
        collections: dict[UUID, set[UUID]] = {product_id: set() for product_id in product_ids}
        if product_ids:
            category_rows = await self.session.execute(
                select(
                    ProductCategoryAssignment.product_id,
                    ProductCategoryAssignment.category_id,
                )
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
        return {
            variant_id: CartPromotionLine(
                variant_id=variant_id,
                product_id=product_id,
                category_ids=frozenset(categories[product_id]),
                collection_ids=frozenset(collections[product_id]),
            )
            for variant_id, product_id in variant_products.items()
        }

    async def lock_variant(self, store_id: UUID, variant_id: UUID) -> bool:
        locked = await self.session.scalar(
            sa.text("SELECT cart_lock_variant(:store_id, :variant_id)"),
            {"store_id": store_id, "variant_id": variant_id},
        )
        return bool(locked)

    async def variant_options(
        self, store_id: UUID, product_id: UUID, variant_id: UUID
    ) -> list[tuple[str, str]]:
        rows = await self.session.execute(
            select(ProductOption.display_name, ProductOptionValue.display_name)
            .join(
                ProductVariantValue,
                and_(
                    ProductVariantValue.store_id == ProductOptionValue.store_id,
                    ProductVariantValue.product_id == ProductOptionValue.product_id,
                    ProductVariantValue.value_id == ProductOptionValue.id,
                ),
            )
            .join(
                ProductOption,
                and_(
                    ProductOption.store_id == ProductOptionValue.store_id,
                    ProductOption.product_id == ProductOptionValue.product_id,
                    ProductOption.id == ProductOptionValue.option_id,
                ),
            )
            .where(
                ProductVariantValue.store_id == store_id,
                ProductVariantValue.product_id == product_id,
                ProductVariantValue.variant_id == variant_id,
                ProductOptionValue.status == "active",
                ProductOption.status == "active",
            )
            .order_by(
                ProductOption.sort_position, ProductOptionValue.sort_position, ProductOption.id
            )
        )
        return [(name, value) for name, value in rows.tuples()]

    async def lock_inventory_levels(self, store_id: UUID, variant_id: UUID) -> None:
        await self.session.execute(
            sa.text("SELECT cart_lock_inventory_levels(:store_id, :variant_id)"),
            {"store_id": store_id, "variant_id": variant_id},
        )

    async def inventory_candidates(
        self, store_id: UUID, variant_id: UUID
    ) -> list[InventoryCandidate]:
        rows = await self.session.execute(
            select(
                InventoryLevel.id,
                InventoryLevel.location_id,
                InventoryLevel.product_id,
                InventoryLevel.variant_id,
                InventoryLevel.on_hand_quantity,
                InventoryLevel.reserved_quantity,
                InventoryLevel.safety_stock_quantity,
                InventoryLevel.allow_backorder,
                InventoryLocation.fulfillment_priority,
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
                InventoryLevel.variant_id == variant_id,
                InventoryLocation.status == "active",
            )
            .order_by(InventoryLocation.fulfillment_priority, InventoryLevel.id)
        )
        return [InventoryCandidate(*row) for row in rows.tuples()]

    async def adjust_inventory(self, store_id: UUID, level_id: UUID, delta: int) -> int:
        value = await self.session.scalar(
            sa.text("SELECT cart_adjust_inventory_level(:store_id, :level_id, :delta)"),
            {"store_id": store_id, "level_id": level_id, "delta": delta},
        )
        if value is None:
            raise RuntimeError("Inventory adjustment returned no result")
        return value

    async def idempotency(
        self, store_id: UUID, cart_id: UUID, key: str
    ) -> CartIdempotencyRecord | None:
        await self.session.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:identity, 0))"),
            {"identity": f"cart:{store_id}:{cart_id}:{key}"},
        )
        return await self.session.scalar(
            select(CartIdempotencyRecord).where(
                CartIdempotencyRecord.store_id == store_id,
                CartIdempotencyRecord.cart_id == cart_id,
                CartIdempotencyRecord.idempotency_key == key,
            )
        )

    def add(self, instance: object) -> None:
        self.session.add(instance)
