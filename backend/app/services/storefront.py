"""Public storefront orchestration over authoritative, read-only store data."""

import asyncio
import base64
import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
)
from app.models.collection import Collection
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.product import Product
from app.repositories.storefront import (
    ResolvedAttributeFilter,
    StorefrontCurrency,
    StorefrontRepository,
)
from app.repositories.storefront_configuration import StorefrontConfigurationRepository
from app.schemas.storefront import (
    Availability,
    PublicAttribute,
    PublicAttributeValue,
    PublicCategory,
    PublicCategoryDetail,
    PublicCategoryPage,
    PublicCollection,
    PublicCollectionDetail,
    PublicCollectionPage,
    PublicCurrency,
    PublicDescription,
    PublicMedia,
    PublicOptionSelection,
    PublicPrice,
    PublicProductDetail,
    PublicProductPage,
    PublicProductSummary,
    PublicVariant,
    StorefrontConfiguration,
)
from app.schemas.storefront_admin import StorefrontDraftDocument
from app.services.description_document import legacy_document
from app.services.media_storage import LocalMediaStorage, MediaStorageError
from app.services.storefront_configuration import (
    StorefrontConfigurationService,
    StorefrontConfigurationValidationError,
)
from app.services.storefront_domain import ResolvedStorefront

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)\Z")


class StorefrontNotFoundError(Exception):
    pass


class StorefrontInputError(ValueError):
    pass


class StorefrontService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = StorefrontRepository(session)

    async def _currency(self, context: ResolvedStorefront) -> StorefrontCurrency:
        currency = await self.repo.currency(context.store_id)
        if currency is None:
            raise StorefrontNotFoundError
        return currency

    async def configuration(self, context: ResolvedStorefront) -> StorefrontConfiguration:
        currency = await self._currency(context)
        presentation = None
        published = await StorefrontConfigurationRepository(self.repo.session).published(
            context.store_id
        )
        if published is not None:
            try:
                document = StorefrontDraftDocument.model_validate_json(
                    json.dumps(
                        {
                            "branding": published.branding,
                            "theme": published.theme,
                            "navigation": published.navigation,
                            "homepage": {"sections": published.homepage},
                        }
                    )
                )
                presentation = await StorefrontConfigurationService(
                    self.repo.session
                ).public_projection(context.store_id, document)
            except (ValidationError, StorefrontConfigurationValidationError):
                raise StorefrontNotFoundError from None
        return StorefrontConfiguration(
            name=context.name,
            slug=context.slug,
            canonical_hostname=context.canonical_hostname,
            currency=PublicCurrency(code=currency.code, minor_unit_count=currency.minor_unit_count),
            presentation=presentation,
        )

    @staticmethod
    def _encode_cursor(kind: str, value: str, identifier: UUID) -> str:
        raw = json.dumps(
            {"v": 1, "kind": kind, "value": value, "id": str(identifier)},
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _decode_cursor(cursor: str | None, kind: str) -> tuple[str, UUID] | None:
        if cursor is None:
            return None
        if len(cursor) > 512 or not re.fullmatch(r"[A-Za-z0-9_-]+", cursor):
            raise StorefrontInputError("Invalid cursor")
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            value = json.loads(base64.urlsafe_b64decode(padded).decode())
            if (
                not isinstance(value, dict)
                or set(value) != {"v", "kind", "value", "id"}
                or value["v"] != 1
                or value["kind"] != kind
                or not isinstance(value["value"], str)
            ):
                raise ValueError
            return value["value"], UUID(value["id"])
        except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
            raise StorefrontInputError("Invalid cursor") from None

    async def categories(
        self, context: ResolvedStorefront, *, cursor: str | None, limit: int
    ) -> PublicCategoryPage:
        decoded = self._decode_cursor(cursor, "category")
        try:
            position_cursor = None if decoded is None else (int(decoded[0]), decoded[1])
        except ValueError:
            raise StorefrontInputError("Invalid cursor") from None
        rows = await self.repo.categories(context.store_id, cursor=position_cursor, limit=limit)
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit and page:
            category = page[-1][0]
            next_cursor = self._encode_cursor("category", str(category.sort_position), category.id)
        return PublicCategoryPage(
            items=[
                PublicCategory(name=category.name, slug=category.slug, parent_slug=parent_slug)
                for category, parent_slug in page
            ],
            next_cursor=next_cursor,
        )

    async def category(self, context: ResolvedStorefront, slug: str) -> PublicCategoryDetail:
        row = await self.repo.category(context.store_id, slug)
        if row is None:
            raise StorefrontNotFoundError
        category, parent_slug = row
        currency = await self._currency(context)
        return PublicCategoryDetail(
            name=category.name,
            slug=category.slug,
            parent_slug=parent_slug,
            product_count=await self.repo.product_count_for_category(
                context.store_id, currency.price_list_id, category.id
            ),
        )

    async def collections(
        self, context: ResolvedStorefront, *, cursor: str | None, limit: int
    ) -> PublicCollectionPage:
        decoded = self._decode_cursor(cursor, "collection")
        try:
            position_cursor = None if decoded is None else (int(decoded[0]), decoded[1])
        except ValueError:
            raise StorefrontInputError("Invalid cursor") from None
        rows = await self.repo.collections(context.store_id, cursor=position_cursor, limit=limit)
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit and page:
            collection = page[-1]
            next_cursor = self._encode_cursor(
                "collection", str(collection.sort_position), collection.id
            )
        return PublicCollectionPage(
            items=[self._collection(row) for row in page], next_cursor=next_cursor
        )

    async def collection(self, context: ResolvedStorefront, slug: str) -> PublicCollectionDetail:
        row = await self.repo.collection(context.store_id, slug)
        if row is None:
            raise StorefrontNotFoundError
        currency = await self._currency(context)
        return PublicCollectionDetail(
            **self._collection(row).model_dump(),
            product_count=await self.repo.product_count_for_collection(
                context.store_id, currency.price_list_id, row.id
            ),
        )

    @staticmethod
    def _collection(row: Collection) -> PublicCollection:
        return PublicCollection(name=row.name, slug=row.slug, description=row.description)

    async def _attribute_filters(
        self, store_id: UUID, raw_filters: list[str]
    ) -> list[ResolvedAttributeFilter]:
        filters: list[ResolvedAttributeFilter] = []
        seen: set[str] = set()
        for raw in raw_filters:
            if len(raw) > 200 or raw.count(":") != 1:
                raise StorefrontInputError("Invalid attribute filter")
            code, raw_value = raw.split(":", 1)
            code = code.casefold()
            if code in seen or _SLUG.fullmatch(code) is None or not raw_value:
                raise StorefrontInputError("Invalid attribute filter")
            seen.add(code)
            definition = await self.repo.attribute_definition(store_id, code)
            if definition is None:
                raise StorefrontInputError("Invalid attribute filter")
            data_type = definition.data_type
            if data_type in {"single_choice", "multiple_choice"}:
                choice_code = raw_value.casefold()
                if _SLUG.fullmatch(choice_code) is None:
                    raise StorefrontInputError("Invalid attribute filter")
                choice = await self.repo.attribute_choice(store_id, definition.id, choice_code)
                if choice is None:
                    raise StorefrontInputError("Invalid attribute filter")
                field, value = "choice_id", choice.id
            elif data_type == "integer":
                if _INTEGER.fullmatch(raw_value) is None:
                    raise StorefrontInputError("Invalid attribute filter")
                field, value = "integer_value", int(raw_value)
            elif data_type == "decimal":
                try:
                    value = Decimal(raw_value)
                except InvalidOperation:
                    raise StorefrontInputError("Invalid attribute filter") from None
                if not value.is_finite() or abs(value) >= Decimal("1000000000000"):
                    raise StorefrontInputError("Invalid attribute filter")
                field = "decimal_value"
            elif data_type == "boolean":
                if raw_value not in {"true", "false"}:
                    raise StorefrontInputError("Invalid attribute filter")
                field, value = "boolean_value", raw_value == "true"
            elif data_type == "date":
                try:
                    value = date.fromisoformat(raw_value)
                except ValueError:
                    raise StorefrontInputError("Invalid attribute filter") from None
                field = "date_value"
            elif data_type in {"short_text", "long_text"}:
                if len(raw_value) > (500 if data_type == "short_text" else 10000):
                    raise StorefrontInputError("Invalid attribute filter")
                field, value = f"{data_type}_value", raw_value
            else:
                raise StorefrontInputError("Invalid attribute filter")
            filters.append(ResolvedAttributeFilter(definition.id, field, value))
        return filters

    async def products(
        self,
        context: ResolvedStorefront,
        *,
        limit: int,
        cursor: str | None,
        sort: str,
        search: str | None,
        category: str | None,
        collection: str | None,
        minimum_price: int | None,
        maximum_price: int | None,
        available_only: bool,
        attribute_filters: list[str],
    ) -> PublicProductPage:
        currency = await self._currency(context)
        if (
            minimum_price is not None
            and maximum_price is not None
            and minimum_price > maximum_price
        ):
            raise StorefrontInputError("Minimum price cannot exceed maximum price")
        normalized_search = " ".join(search.split()) if search else None
        if normalized_search == "":
            normalized_search = None
        decoded = self._decode_cursor(cursor, f"product:{sort}")
        if decoded is not None:
            try:
                if sort == "newest":
                    published = datetime.fromisoformat(decoded[0])
                    if published.tzinfo is None:
                        raise ValueError
                elif sort in {"price_asc", "price_desc"}:
                    if int(decoded[0]) < 0:
                        raise ValueError
            except ValueError:
                raise StorefrontInputError("Invalid cursor") from None
        resolved_filters = await self._attribute_filters(context.store_id, attribute_filters)
        rows = await self.repo.products(
            context.store_id,
            currency.price_list_id,
            limit=limit,
            sort=sort,
            cursor=decoded,
            search=normalized_search,
            category_slug=category,
            collection_slug=collection,
            minimum_price=minimum_price,
            maximum_price=maximum_price,
            available_only=available_only,
            attributes=resolved_filters,
        )
        page = rows[:limit]
        items = await self._summaries(
            context,
            currency,
            [(product, price) for product, price, _cursor_value in page],
        )
        next_cursor = None
        if len(rows) > limit and page:
            product, _price, cursor_value = page[-1]
            next_cursor = self._encode_cursor(f"product:{sort}", cursor_value, product.id)
        return PublicProductPage(items=items, next_cursor=next_cursor)

    @staticmethod
    def _availability(value: tuple[bool, bool] | None) -> Availability:
        if value and value[0]:
            return "in_stock"
        if value and value[1]:
            return "backorder"
        return "out_of_stock"

    @staticmethod
    def _price(currency: StorefrontCurrency, amount: int) -> PublicPrice:
        return PublicPrice(
            amount_minor=amount,
            currency_code=currency.code,
            minor_unit_count=currency.minor_unit_count,
        )

    @staticmethod
    def _media(
        assignment: ProductMediaAssignment | VariantMediaAssignment, asset: MediaAsset
    ) -> PublicMedia:
        if asset.width is None or asset.height is None or asset.mime_type is None:
            raise StorefrontNotFoundError
        return PublicMedia(
            url=f"{get_settings().api_v1_prefix}/storefront/media/{asset.id}",
            alt_text=assignment.alt_text,
            width=asset.width,
            height=asset.height,
            mime_type=asset.mime_type,
            is_primary=isinstance(assignment, ProductMediaAssignment) and assignment.is_primary,
        )

    async def _summaries(
        self,
        context: ResolvedStorefront,
        currency: StorefrontCurrency,
        rows: list[tuple[Product, int]],
    ) -> list[PublicProductSummary]:
        product_ids = {product.id for product, _price in rows}
        media = await self.repo.primary_media_for_products(context.store_id, product_ids)
        availability = await self.repo.product_availability(
            context.store_id, currency.price_list_id, product_ids
        )
        items: list[PublicProductSummary] = []
        for product, price in rows:
            primary = media.get(product.id)
            if primary is None:
                continue
            items.append(
                PublicProductSummary(
                    name=product.name,
                    slug=product.slug,
                    short_description=product.short_description,
                    price=self._price(currency, price),
                    primary_image=self._media(*primary),
                    availability=self._availability(availability.get(product.id)),
                )
            )
        return items

    async def product(
        self, context: ResolvedStorefront, slug: str, *, related_limit: int = 6
    ) -> PublicProductDetail:
        currency = await self._currency(context)
        row = await self.repo.product(context.store_id, currency.price_list_id, slug)
        if row is None:
            raise StorefrontNotFoundError
        product, minimum_price = row
        categories = await self.repo.product_categories(context.store_id, product.id)
        collections = await self.repo.product_collections(context.store_id, product.id)
        product_gallery_rows, variant_gallery_rows = await self.repo.galleries(
            context.store_id, product.id
        )
        primary_row = next((row for row in product_gallery_rows if row[0].is_primary), None)
        if primary_row is None:
            raise StorefrontNotFoundError
        variants = await self.repo.variants(context.store_id, product.id, currency.price_list_id)
        if not variants:
            raise StorefrontNotFoundError
        variant_ids = {variant.id for variant, _price in variants}
        selections = await self.repo.selections(context.store_id, product.id, variant_ids)
        selections_by_variant: dict[UUID, list[PublicOptionSelection]] = defaultdict(list)
        for selection, option, value in selections:
            selections_by_variant[selection.variant_id].append(
                PublicOptionSelection(
                    option_code=option.code,
                    option_name=option.display_name,
                    value_code=value.code,
                    value_name=value.display_name,
                )
            )
        variant_gallery: dict[UUID, list[PublicMedia]] = defaultdict(list)
        for assignment, asset in variant_gallery_rows:
            variant_gallery[assignment.variant_id].append(self._media(assignment, asset))
        availability = await self.repo.availability(context.store_id, variant_ids)
        public_variants = [
            PublicVariant(
                id=variant.id,
                selections=selections_by_variant[variant.id],
                price=self._price(currency, price),
                selling_unit_code=variant.selling_unit_code,
                minimum_quantity=variant.minimum_quantity,
                quantity_step=variant.quantity_step,
                quantity_scale=variant.quantity_scale,
                availability=self._availability(availability.get(variant.id)),
                gallery=variant_gallery[variant.id],
            )
            for variant, price in variants
        ]
        description = await self.repo.description(context.store_id, product.id)
        if description is None:
            document, plain_text = legacy_document(product.description)
        else:
            document, plain_text = description.document, description.plain_text
        attributes, attribute_ids = await self._attributes(context, product.id)
        related_rows = await self.repo.related_products(
            context.store_id,
            currency.price_list_id,
            product.id,
            {category.id for category, _parent_slug in categories},
            {collection.id for collection in collections},
            attribute_ids,
            related_limit,
        )
        related = await self._summaries(context, currency, related_rows)
        product_availability = self._availability(
            (
                any(item.availability == "in_stock" for item in public_variants),
                any(item.availability == "backorder" for item in public_variants),
            )
        )
        return PublicProductDetail(
            name=product.name,
            slug=product.slug,
            short_description=product.short_description,
            description=PublicDescription(document=document, plain_text=plain_text),
            categories=[
                PublicCategory(
                    name=item.name,
                    slug=item.slug,
                    parent_slug=parent_slug,
                )
                for item, parent_slug in categories
            ],
            collections=[self._collection(item) for item in collections],
            attributes=attributes,
            variants=public_variants,
            price=self._price(currency, minimum_price),
            primary_image=self._media(*primary_row),
            gallery=[self._media(assignment, asset) for assignment, asset in product_gallery_rows],
            availability=product_availability,
            related_products=related,
        )

    async def _attributes(
        self, context: ResolvedStorefront, product_id: UUID
    ) -> tuple[list[PublicAttribute], set[UUID]]:
        rows = await self.repo.attributes(context.store_id, product_id)
        grouped: dict[
            UUID,
            tuple[AttributeDefinition, CategoryAttributeAssignment, list[PublicAttributeValue]],
        ] = {}
        seen_values: set[UUID] = set()
        for value, definition, choice, assignment in rows:
            if value.id in seen_values:
                continue
            seen_values.add(value.id)
            public_value = self._attribute_value(value, choice)
            if definition.id not in grouped:
                grouped[definition.id] = (definition, assignment, [])
            grouped[definition.id][2].append(public_value)
        attributes = [
            PublicAttribute(
                code=definition.code,
                name=definition.name,
                data_type=definition.data_type,
                unit_code=definition.unit_code,
                display_group=assignment.display_group,
                filterable=assignment.filterable,
                values=values,
            )
            for definition, assignment, values in grouped.values()
        ]
        return attributes, set(grouped)

    @staticmethod
    def _attribute_value(
        value: ProductAttributeValue, choice: AttributeChoice | None
    ) -> PublicAttributeValue:
        if choice is not None:
            return PublicAttributeValue(
                value=choice.code, choice_code=choice.code, choice_label=choice.label
            )
        raw = next(
            item
            for item in (
                value.short_text_value,
                value.long_text_value,
                value.integer_value,
                format(value.decimal_value, "f") if value.decimal_value is not None else None,
                value.boolean_value,
                value.date_value.isoformat() if value.date_value is not None else None,
            )
            if item is not None
        )
        return PublicAttributeValue(value=raw)

    async def variant(
        self, context: ResolvedStorefront, product_slug: str, variant_id: UUID
    ) -> PublicVariant:
        product = await self.product(context, product_slug, related_limit=0)
        variant = next((item for item in product.variants if item.id == variant_id), None)
        if variant is None:
            raise StorefrontNotFoundError
        return variant

    async def media_content(
        self, context: ResolvedStorefront, asset_id: UUID
    ) -> tuple[bytes, str, str]:
        currency = await self._currency(context)
        asset = await self.repo.public_media_asset(
            context.store_id, currency.price_list_id, asset_id
        )
        if (
            asset is None
            or asset.mime_type is None
            or asset.byte_size is None
            or asset.checksum_sha256 is None
        ):
            raise StorefrontNotFoundError
        try:
            storage = await asyncio.to_thread(LocalMediaStorage, get_settings())
            if asset.storage_provider != storage.provider_name or not await asyncio.to_thread(
                storage.available,
                asset.storage_key,
                asset.byte_size,
                asset.checksum_sha256,
            ):
                raise StorefrontNotFoundError
            content = await asyncio.to_thread(storage.read, asset.storage_key)
        except MediaStorageError:
            raise StorefrontNotFoundError from None
        return content, asset.mime_type, asset.checksum_sha256
