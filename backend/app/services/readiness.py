import asyncio
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.product import Product
from app.models.product_variant import ProductVariant
from app.repositories.attributes import AttributeRepository
from app.repositories.catalog import CatalogRepository
from app.repositories.media import MediaRepository
from app.repositories.pricing import PricingRepository
from app.repositories.variants import VariantRepository
from app.schemas.pricing import (
    ReadinessBlocker,
    ReadinessBlockerCode,
    ReadinessResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.media_storage import LocalMediaStorage, MediaStorageError
from app.services.variant_rules import combination_key, validate_quantities


def _now() -> datetime:
    return datetime.now(UTC)


def _primary_media_available(key: str, size: int, checksum: str) -> bool:
    return LocalMediaStorage(get_settings()).available(key, size, checksum)


class ReadinessBlockedError(Exception):
    def __init__(self, readiness: ReadinessResponse) -> None:
        super().__init__("Catalog record is not ready for activation")
        self.readiness = readiness


class ReadinessConflictError(ReadinessBlockedError):
    pass


class ReadinessService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._catalog = CatalogRepository(session)
        self._variants = VariantRepository(session)
        self._pricing = PricingRepository(session)
        self._audit = AuditService(session)
        self._attributes = AttributeRepository(session)
        self._media = MediaRepository(session)

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    @staticmethod
    def _add(
        blockers: list[ReadinessBlocker],
        code: ReadinessBlockerCode,
        message: str,
        *,
        product_id: UUID | None = None,
        variant_id: UUID | None = None,
    ) -> None:
        if any(
            blocker.code == code
            and blocker.product_id == product_id
            and blocker.variant_id == variant_id
            for blocker in blockers
        ):
            return
        blockers.append(
            ReadinessBlocker(
                code=code,
                message=message,
                product_id=product_id,
                variant_id=variant_id,
            )
        )

    async def _currency_blockers(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID | None,
    ) -> tuple[list[ReadinessBlocker], UUID | None]:
        blockers: list[ReadinessBlocker] = []
        settings = await self._pricing.currency_settings(context=context)
        if settings is None:
            self._add(
                blockers,
                ReadinessBlockerCode.STORE_CURRENCY_NOT_INITIALIZED,
                "Initialize the store currency before activation.",
                product_id=product_id,
                variant_id=variant_id,
            )
            return blockers, None
        default_price_list = await self._pricing.default_price_list(context=context)
        if default_price_list is None:
            self._add(
                blockers,
                ReadinessBlockerCode.DEFAULT_PRICE_LIST_MISSING,
                "Create the store default price list before activation.",
                product_id=product_id,
                variant_id=variant_id,
            )
            return blockers, None
        if (
            default_price_list.status != "active"
            or default_price_list.archived_at is not None
            or default_price_list.currency_code != settings.default_currency_code
        ):
            self._add(
                blockers,
                ReadinessBlockerCode.DEFAULT_PRICE_LIST_INACTIVE,
                "Restore an active default price list for the store currency.",
                product_id=product_id,
                variant_id=variant_id,
            )
            return blockers, default_price_list.id
        currency = await self._pricing.currency(default_price_list.currency_code)
        if (
            currency is None
            or not currency.is_active
            or not currency.is_storefront_selectable
            or currency.minor_unit_count is None
        ):
            self._add(
                blockers,
                ReadinessBlockerCode.STORE_CURRENCY_NOT_INITIALIZED,
                "The store currency is unavailable for sellable prices.",
                product_id=product_id,
                variant_id=variant_id,
            )
        return blockers, default_price_list.id

    async def _evaluate_variant(
        self,
        *,
        context: StoreAccessContext,
        product: Product | None,
        product_id: UUID,
        variant: ProductVariant | None,
        variant_id: UUID,
    ) -> ReadinessResponse:
        blockers: list[ReadinessBlocker] = []
        if product is None:
            self._add(
                blockers,
                ReadinessBlockerCode.PRODUCT_MISSING,
                "The product is unavailable.",
                product_id=product_id,
                variant_id=variant_id,
            )
        elif product.status == "archived":
            self._add(
                blockers,
                ReadinessBlockerCode.PRODUCT_ARCHIVED,
                "Archived products cannot be activated.",
                product_id=product_id,
                variant_id=variant_id,
            )
        if variant is None:
            self._add(
                blockers,
                ReadinessBlockerCode.VARIANT_MISSING,
                "The variant is unavailable.",
                product_id=product_id,
                variant_id=variant_id,
            )
            return ReadinessResponse(
                ready=False,
                blockers=blockers,
                product_version=product.version if product is not None else None,
            )
        if variant.product_id != product_id or variant.store_id != context.store_id:
            self._add(
                blockers,
                ReadinessBlockerCode.OWNERSHIP_INVALID,
                "The variant does not belong to this product and store.",
                product_id=product_id,
                variant_id=variant_id,
            )
        if variant.status == "archived":
            self._add(
                blockers,
                ReadinessBlockerCode.VARIANT_ARCHIVED,
                "Archived variants cannot be activated.",
                product_id=product_id,
                variant_id=variant_id,
            )
        if variant.sku is None:
            self._add(
                blockers,
                ReadinessBlockerCode.VARIANT_SKU_MISSING,
                "Add a SKU before activating the variant.",
                product_id=product_id,
                variant_id=variant_id,
            )

        options = await self._pricing.product_options(context=context, product_id=product_id)
        values = await self._pricing.product_option_values(context=context, product_id=product_id)
        selections = await self._pricing.variant_selections(
            context=context, product_id=product_id, variant_id=variant_id
        )
        option_by_id = {option.id: option for option in options}
        value_by_id = {(value.option_id, value.id): value for value in values}
        selections_by_option: dict[UUID, list] = {}
        for selection in selections:
            selections_by_option.setdefault(selection.option_id, []).append(selection)
        for option in options:
            selected = selections_by_option.get(option.id, [])
            if option.status == "active" and not selected:
                self._add(
                    blockers,
                    ReadinessBlockerCode.OPTION_SELECTION_INCOMPLETE,
                    "Select one value for every active option.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
            if len(selected) > 1:
                self._add(
                    blockers,
                    ReadinessBlockerCode.OPTION_SELECTION_DUPLICATE,
                    "Select no more than one value for each option.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
        for selection in selections:
            option = option_by_id.get(selection.option_id)
            value = value_by_id.get((selection.option_id, selection.value_id))
            if option is None or value is None:
                self._add(
                    blockers,
                    ReadinessBlockerCode.OWNERSHIP_INVALID,
                    "A selected option value does not belong to this product.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
                continue
            if option.status != "active":
                self._add(
                    blockers,
                    ReadinessBlockerCode.OPTION_UNAVAILABLE,
                    "A selected option is archived or inactive.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
            if value.status != "active":
                self._add(
                    blockers,
                    ReadinessBlockerCode.OPTION_VALUE_UNAVAILABLE,
                    "A selected option value is archived or inactive.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
        selection_pairs = [(selection.option_id, selection.value_id) for selection in selections]
        combination_is_invalid = variant.combination_key != combination_key(selection_pairs)
        combination_is_invalid = (
            combination_is_invalid
            or await self._pricing.combination_conflicts(
                context=context, product_id=product_id, variant=variant
            )
        )
        if combination_is_invalid:
            self._add(
                blockers,
                ReadinessBlockerCode.COMBINATION_INVALID,
                "The variant option combination conflicts with current catalog topology.",
                product_id=product_id,
                variant_id=variant_id,
            )

        unit = await self._pricing.selling_unit(variant.selling_unit_code)
        try:
            if unit is None or not unit.is_active:
                raise ValueError
            validate_quantities(
                unit=unit,
                minimum=variant.minimum_quantity,
                step=variant.quantity_step,
                scale=variant.quantity_scale,
            )
        except (ValueError, CatalogValidationError):
            self._add(
                blockers,
                ReadinessBlockerCode.SELLING_UNIT_INVALID,
                "Choose an active selling unit with valid quantity settings.",
                product_id=product_id,
                variant_id=variant_id,
            )

        currency_blockers, default_price_list_id = await self._currency_blockers(
            context=context, product_id=product_id, variant_id=variant_id
        )
        blockers.extend(currency_blockers)
        if default_price_list_id is not None:
            price = await self._pricing.get_price_by_pair(
                context=context,
                variant_id=variant_id,
                price_list_id=default_price_list_id,
            )
            if price is None:
                self._add(
                    blockers,
                    ReadinessBlockerCode.DEFAULT_PRICE_MISSING,
                    "Add a price in the default price list before activation.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
            elif price.amount_minor <= 0:
                self._add(
                    blockers,
                    ReadinessBlockerCode.DEFAULT_PRICE_NOT_POSITIVE,
                    "Set the default price to a positive minor-unit amount.",
                    product_id=product_id,
                    variant_id=variant_id,
                )
        return ReadinessResponse(
            ready=not blockers,
            blockers=blockers,
            product_version=product.version if product is not None else None,
            variant_version=variant.version,
        )

    async def variant_readiness(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
    ) -> ReadinessResponse:
        context.require(Permission.PRODUCT_READ)
        product = await self._catalog.get_product(context=context, product_id=product_id)
        variant = await self._variants.get_variant(context=context, variant_id=variant_id)
        return await self._evaluate_variant(
            context=context,
            product=product,
            product_id=product_id,
            variant=variant,
            variant_id=variant_id,
        )

    async def product_readiness(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
    ) -> ReadinessResponse:
        context.require(Permission.PRODUCT_READ)
        product = await self._catalog.get_product(context=context, product_id=product_id)
        blockers: list[ReadinessBlocker] = []
        if product is None:
            self._add(
                blockers,
                ReadinessBlockerCode.PRODUCT_MISSING,
                "The product is unavailable.",
                product_id=product_id,
            )
            return ReadinessResponse(ready=False, blockers=blockers)
        if product.status == "archived":
            self._add(
                blockers,
                ReadinessBlockerCode.PRODUCT_ARCHIVED,
                "Archived products cannot be activated.",
                product_id=product_id,
            )
        primary = await self._media.primary_asset(context.store_id, product_id)
        if primary is None:
            self._add(
                blockers,
                ReadinessBlockerCode.PRODUCT_MEDIA_MISSING,
                "Add a ready primary product image before activation.",
                product_id=product_id,
            )
        else:
            _assignment, asset = primary
            available = False
            if (
                asset is not None
                and asset.store_id == context.store_id
                and asset.status == "ready"
                and asset.byte_size is not None
                and asset.checksum_sha256 is not None
                and asset.storage_provider == "local"
            ):
                try:
                    available = await asyncio.to_thread(
                        _primary_media_available,
                        asset.storage_key,
                        asset.byte_size,
                        asset.checksum_sha256,
                    )
                except MediaStorageError:
                    pass
            if not available:
                self._add(
                    blockers,
                    ReadinessBlockerCode.PRODUCT_MEDIA_UNAVAILABLE,
                    "Replace the unavailable primary product image before activation.",
                    product_id=product_id,
                )
        assignments = await self._attributes.product_assignments(context.store_id, product_id)
        required_ids = {
            assignment.attribute_definition_id
            for _, assignment in assignments
            if assignment.required
        }
        applicable_ids = {assignment.attribute_definition_id for _, assignment in assignments}
        if applicable_ids:
            current_values = [
                value
                for value in await self._attributes.values(context.store_id, product_id)
                if value.attribute_definition_id in applicable_ids
            ]
            present_ids = {value.attribute_definition_id for value in current_values}
            if required_ids - present_ids:
                self._add(
                    blockers,
                    ReadinessBlockerCode.REQUIRED_ATTRIBUTES_MISSING,
                    "Set required category attributes before activation.",
                    product_id=product_id,
                )
            if current_values:
                definitions = await self._attributes.definitions_by_ids(
                    context.store_id, present_ids
                )
                choices = await self._attributes.choices_for_store(
                    context.store_id,
                    {value.choice_id for value in current_values if value.choice_id is not None},
                )
                if any(
                    (definition := definitions.get(value.attribute_definition_id)) is None
                    or definition.status != "active"
                    or (
                        value.choice_id is not None
                        and (
                            (choice := choices.get(value.choice_id)) is None
                            or choice.attribute_definition_id != value.attribute_definition_id
                            or choice.status != "active"
                        )
                    )
                    for value in current_values
                ):
                    self._add(
                        blockers,
                        ReadinessBlockerCode.ATTRIBUTE_VALUE_UNAVAILABLE,
                        "Replace unavailable attribute values before activation.",
                        product_id=product_id,
                    )
        currency_blockers, _ = await self._currency_blockers(
            context=context, product_id=product_id, variant_id=None
        )
        blockers.extend(currency_blockers)
        variants = await self._pricing.product_variants(context=context, product_id=product_id)
        current_variants = [variant for variant in variants if variant.status != "archived"]
        if not current_variants:
            self._add(
                blockers,
                ReadinessBlockerCode.NO_VARIANTS,
                "Create a variant before activating the product.",
                product_id=product_id,
            )
        readiness = [
            (
                variant,
                await self._evaluate_variant(
                    context=context,
                    product=product,
                    product_id=product_id,
                    variant=variant,
                    variant_id=variant.id,
                ),
            )
            for variant in current_variants
        ]
        if current_variants and not any(result.ready for _, result in readiness):
            self._add(
                blockers,
                ReadinessBlockerCode.NO_ELIGIBLE_VARIANT,
                "Resolve variant readiness blockers before activating the product.",
                product_id=product_id,
            )
        if not any(variant.status == "active" and result.ready for variant, result in readiness):
            self._add(
                blockers,
                ReadinessBlockerCode.NO_ACTIVE_SELLABLE_VARIANT,
                "Activate at least one sellable variant before activating the product.",
                product_id=product_id,
            )
        return ReadinessResponse(
            ready=not blockers,
            blockers=blockers,
            product_version=product.version,
        )

    async def activate_variant(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        expected_product_version: int,
        expected_variant_version: int,
    ) -> tuple[ProductVariant, int]:
        context.require(Permission.PRODUCT_MANAGE)
        if not await self._catalog.lock_active_store(context=context):
            raise CatalogNotFoundError
        product = await self._catalog.get_product(
            context=context, product_id=product_id, for_update=True
        )
        if product is None:
            raise CatalogNotFoundError
        if product.version != expected_product_version:
            raise ReadinessConflictError(
                ReadinessResponse(
                    ready=False,
                    blockers=[
                        ReadinessBlocker(
                            code=ReadinessBlockerCode.STALE_VERSION,
                            message="Reload the product before activating this variant.",
                            product_id=product_id,
                            variant_id=variant_id,
                        )
                    ],
                    product_version=product.version,
                )
            )
        variant = await self._variants.get_variant(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            for_update=True,
        )
        if variant is None:
            raise CatalogNotFoundError
        if variant.version != expected_variant_version:
            raise ReadinessConflictError(
                ReadinessResponse(
                    ready=False,
                    blockers=[
                        ReadinessBlocker(
                            code=ReadinessBlockerCode.STALE_VERSION,
                            message="Reload the variant before activating it.",
                            product_id=product_id,
                            variant_id=variant_id,
                        )
                    ],
                    product_version=product.version,
                    variant_version=variant.version,
                )
            )
        readiness = await self._evaluate_variant(
            context=context,
            product=product,
            product_id=product_id,
            variant=variant,
            variant_id=variant_id,
        )
        if not readiness.ready:
            raise ReadinessBlockedError(readiness)
        if variant.status == "active":
            return variant, product.version
        now = _now()
        variant.status = "active"
        variant.version += 1
        variant.updated_at = now
        product.version += 1
        product.updated_at = now
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_variant.activated",
            subject_type="product_variant",
            subject_id=variant.id,
        )
        return variant, product.version

    async def activate_product(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
    ) -> Product:
        context.require(Permission.PRODUCT_MANAGE)
        if not await self._catalog.lock_active_store(context=context):
            raise CatalogNotFoundError
        product = await self._catalog.get_product(
            context=context, product_id=product_id, for_update=True
        )
        if product is None:
            raise CatalogNotFoundError
        if product.version != expected_version:
            raise ReadinessConflictError(
                ReadinessResponse(
                    ready=False,
                    blockers=[
                        ReadinessBlocker(
                            code=ReadinessBlockerCode.STALE_VERSION,
                            message="Reload the product before activating it.",
                            product_id=product_id,
                        )
                    ],
                    product_version=product.version,
                )
            )
        await self._pricing.product_variants(
            context=context, product_id=product_id, for_update=True
        )
        readiness = await self.product_readiness(context=context, product_id=product_id)
        if not readiness.ready:
            raise ReadinessBlockedError(readiness)
        if product.status == "active":
            return product
        now = _now()
        product.status = "active"
        product.published_at = now
        product.updated_at = now
        product.version += 1
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product.activated",
            subject_type="product",
            subject_id=product.id,
        )
        return product
