from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.repositories.catalog import CatalogRepository
from app.repositories.pricing import PricingRepository, VariantPriceView
from app.repositories.variants import VariantRepository
from app.schemas.pricing import (
    VariantPriceBulkEntry,
    VariantPriceCreateRequest,
    VariantPriceUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)


def _now() -> datetime:
    return datetime.now(UTC)


class PricingService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._catalog = CatalogRepository(session)
        self._variants = VariantRepository(session)
        self._repository = PricingRepository(session)
        self._audit = AuditService(session)

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    async def _lock_product(self, *, context: StoreAccessContext, product_id: UUID) -> Product:
        context.require(Permission.PRODUCT_MANAGE)
        if not await self._catalog.lock_active_store(context=context):
            raise CatalogNotFoundError
        product = await self._catalog.get_product(
            context=context, product_id=product_id, for_update=True
        )
        if product is None:
            raise CatalogNotFoundError
        if product.status == "archived":
            raise CatalogValidationError("Archived products cannot be priced")
        return product

    async def _lock_variant(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
    ) -> ProductVariant:
        variant = await self._variants.get_variant(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            for_update=True,
        )
        if variant is None:
            raise CatalogNotFoundError
        if variant.status == "archived":
            raise CatalogValidationError("Archived variants cannot be priced")
        return variant

    async def _validate_price_list(self, price_list: PriceList | None) -> PriceList:
        if price_list is None:
            raise CatalogValidationError("Price list is unavailable")
        if price_list.status != "active" or price_list.archived_at is not None:
            raise CatalogValidationError("Archived price lists cannot be used")
        currency = await self._repository.currency(price_list.currency_code)
        if currency is None or not currency.is_active or currency.minor_unit_count is None:
            raise CatalogValidationError("Price-list currency is unavailable")
        return price_list

    async def list_variant_prices(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
    ) -> list[VariantPriceView]:
        context.require(Permission.PRODUCT_READ)
        product = await self._catalog.get_product(context=context, product_id=product_id)
        variant = await self._variants.get_variant(
            context=context, product_id=product_id, variant_id=variant_id
        )
        if product is None or variant is None:
            raise CatalogNotFoundError
        return await self._repository.list_variant_prices(
            context=context, product_id=product_id, variant_id=variant_id
        )

    async def search_product_prices(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID | None,
        price_list_id: UUID | None,
        limit: int,
    ) -> list[VariantPriceView]:
        context.require(Permission.PRODUCT_READ)
        if await self._catalog.get_product(context=context, product_id=product_id) is None:
            raise CatalogNotFoundError
        return await self._repository.search_product_prices(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_list_id=price_list_id,
            limit=limit,
        )

    async def get_price(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        price_id: UUID,
    ) -> VariantPriceView:
        context.require(Permission.PRODUCT_READ)
        view = await self._repository.get_price_view(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
        )
        if view is None:
            raise CatalogNotFoundError
        return view

    async def create_price(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        payload: VariantPriceCreateRequest,
    ) -> VariantPriceView:
        await self._lock_product(context=context, product_id=product_id)
        await self._lock_variant(context=context, product_id=product_id, variant_id=variant_id)
        price_lists = await self._repository.price_lists_by_ids(
            context=context, price_list_ids={payload.price_list_id}
        )
        await self._validate_price_list(price_lists.get(payload.price_list_id))
        if (
            await self._repository.get_price_by_pair(
                context=context,
                variant_id=variant_id,
                price_list_id=payload.price_list_id,
                for_update=True,
            )
            is not None
        ):
            raise CatalogConflictError
        price = ProductVariantPrice(
            store_id=context.store_id,
            product_id=product_id,
            product_variant_id=variant_id,
            price_list_id=payload.price_list_id,
            amount_minor=payload.amount_minor,
        )
        self._repository.add(price)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_variant_price.created",
            subject_type="product_variant_price",
            subject_id=price.id,
        )
        view = await self._repository.get_price_view(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price.id,
        )
        assert view is not None
        return view

    async def update_price(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        price_id: UUID,
        payload: VariantPriceUpdateRequest,
    ) -> VariantPriceView:
        await self._lock_product(context=context, product_id=product_id)
        await self._lock_variant(context=context, product_id=product_id, variant_id=variant_id)
        current = await self._repository.get_price(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
        )
        if current is None:
            raise CatalogNotFoundError
        price_lists = await self._repository.price_lists_by_ids(
            context=context, price_list_ids={current.price_list_id}
        )
        await self._validate_price_list(price_lists.get(current.price_list_id))
        price = await self._repository.get_price(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
            for_update=True,
        )
        assert price is not None
        if price.version != payload.expected_version:
            raise CatalogConflictError
        if price.amount_minor != payload.amount_minor:
            price.amount_minor = payload.amount_minor
            price.version += 1
            price.updated_at = _now()
            await self._flush()
            self._audit.record_store_event(
                context=context,
                action="product_variant_price.updated",
                subject_type="product_variant_price",
                subject_id=price.id,
            )
        view = await self._repository.get_price_view(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            price_id=price_id,
        )
        assert view is not None
        return view

    async def bulk_upsert(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        entries: list[VariantPriceBulkEntry],
    ) -> tuple[list[VariantPriceView], int]:
        context.require(Permission.PRODUCT_MANAGE)
        if not entries:
            raise CatalogValidationError("At least one price entry is required")
        if len(entries) > 500:
            raise CatalogValidationError("At most 500 price entries may be requested")
        requested_pairs = [(entry.variant_id, entry.price_list_id) for entry in entries]
        if len(requested_pairs) != len(set(requested_pairs)):
            raise CatalogValidationError("Variant and price-list pairs must be unique")

        await self._lock_product(context=context, product_id=product_id)
        variant_ids = {entry.variant_id for entry in entries}
        price_list_ids = {entry.price_list_id for entry in entries}
        pairs = set(requested_pairs)
        variants = await self._repository.variants_by_ids(
            context=context,
            product_id=product_id,
            variant_ids=variant_ids,
            for_update=True,
        )
        price_lists = await self._repository.price_lists_by_ids(
            context=context,
            price_list_ids=price_list_ids,
        )
        existing = await self._repository.prices_by_pairs(
            context=context, pairs=pairs, for_update=True
        )

        if set(variants) != variant_ids:
            raise CatalogValidationError("One or more variants are unavailable")
        if any(variant.status == "archived" for variant in variants.values()):
            raise CatalogValidationError("Archived variants cannot be priced")
        if set(price_lists) != price_list_ids:
            raise CatalogValidationError("One or more price lists are unavailable")
        for price_list in price_lists.values():
            await self._validate_price_list(price_list)
        for entry in entries:
            current = existing.get((entry.variant_id, entry.price_list_id))
            if current is None and entry.expected_version is not None:
                raise CatalogConflictError
            if current is not None and entry.expected_version != current.version:
                raise CatalogConflictError

        changed_count = 0
        for entry in entries:
            pair = (entry.variant_id, entry.price_list_id)
            current = existing.get(pair)
            if current is None:
                current = ProductVariantPrice(
                    store_id=context.store_id,
                    product_id=product_id,
                    product_variant_id=entry.variant_id,
                    price_list_id=entry.price_list_id,
                    amount_minor=entry.amount_minor,
                )
                self._repository.add(current)
                existing[pair] = current
                changed_count += 1
            elif current.amount_minor != entry.amount_minor:
                current.amount_minor = entry.amount_minor
                current.version += 1
                current.updated_at = _now()
                changed_count += 1
        if changed_count:
            await self._flush()
            self._audit.record_store_event(
                context=context,
                action="product_variant_prices.bulk_changed",
                subject_type="product",
                subject_id=product_id,
            )
        views = await self._repository.views_by_pairs(context=context, pairs=pairs)
        return [views[(entry.variant_id, entry.price_list_id)] for entry in entries], changed_count
