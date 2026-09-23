from datetime import UTC, datetime
from itertools import product as cartesian_product
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_value import ProductVariantValue
from app.repositories.catalog import CatalogRepository
from app.repositories.variants import VariantRepository
from app.schemas.variants import (
    CombinationPageResponse,
    CombinationRequest,
    CombinationResult,
    GenerateVariantsRequest,
    OptionCreateRequest,
    OptionUpdateRequest,
    OptionValueChangeRequest,
    OptionValueCreateRequest,
    VariantArchiveRequest,
    VariantCreateRequest,
    VariantSelectionInput,
    VariantUpdateRequest,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.variant_rules import (
    combination_key,
    normalize_sku,
    validate_barcode,
    validate_quantities,
)


def _now() -> datetime:
    return datetime.now(UTC)


class VariantService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._catalog = CatalogRepository(session)
        self._repository = VariantRepository(session)
        self._audit = AuditService(session)

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    async def _product(
        self, *, context: StoreAccessContext, product_id: UUID, expected_version: int | None = None
    ) -> Product:
        context.require(
            Permission.PRODUCT_MANAGE if expected_version is not None else Permission.PRODUCT_READ
        )
        if expected_version is not None and not await self._catalog.lock_active_store(
            context=context
        ):
            raise CatalogNotFoundError
        product = await self._catalog.get_product(
            context=context, product_id=product_id, for_update=expected_version is not None
        )
        if product is None:
            raise CatalogNotFoundError
        if expected_version is not None:
            if product.version != expected_version:
                raise CatalogConflictError
            if product.status != "draft":
                raise CatalogValidationError("Only draft products can change variant topology")
        return product

    @staticmethod
    def _touch(product: Product) -> None:
        product.version += 1
        product.updated_at = _now()

    @staticmethod
    def _check_version(actual: int, expected: int) -> None:
        if actual != expected:
            raise CatalogConflictError

    async def list_selling_units(self, *, context: StoreAccessContext) -> list:
        context.require(Permission.PRODUCT_READ)
        return await self._repository.list_selling_units()

    async def list_options(
        self, *, context: StoreAccessContext, product_id: UUID
    ) -> list[ProductOption]:
        await self._product(context=context, product_id=product_id)
        return await self._repository.list_options(context=context, product_id=product_id)

    async def create_option(
        self, *, context: StoreAccessContext, product_id: UUID, payload: OptionCreateRequest
    ) -> ProductOption:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        if await self._repository.active_option_count(context=context, product_id=product_id) >= 5:
            raise CatalogValidationError("A product can have at most five active options")
        default = await self._repository.variants_by_keys(
            context=context, product_id=product_id, keys={""}
        )
        if "" in default and default[""].status != "archived":
            raise CatalogValidationError(
                "Archive the default variant before adding the first option"
            )
        if await self._repository.has_current_variants(context=context, product_id=product_id):
            raise CatalogValidationError("Archive current variants before adding an option")
        option = ProductOption(
            store_id=context.store_id,
            product_id=product_id,
            code=payload.code,
            display_name=payload.display_name,
            sort_position=payload.sort_position,
        )
        self._repository.add(option)
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option.created",
            subject_type="product_option",
            subject_id=option.id,
        )
        return option

    async def _locked_option(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        expected_version: int,
    ) -> ProductOption:
        option = await self._repository.get_option(
            context=context, product_id=product_id, option_id=option_id, for_update=True
        )
        if option is None:
            raise CatalogNotFoundError
        self._check_version(option.version, expected_version)
        if option.status == "archived":
            raise CatalogConflictError
        return option

    async def update_option(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        payload: OptionUpdateRequest,
    ) -> ProductOption:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=payload.expected_version,
        )
        if payload.display_name is not None:
            option.display_name = payload.display_name
        option.version += 1
        option.updated_at = _now()
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option.updated",
            subject_type="product_option",
            subject_id=option.id,
        )
        return option

    async def reorder_option(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        expected_product_version: int,
        expected_version: int,
        sort_position: int,
    ) -> ProductOption:
        parent = await self._product(
            context=context, product_id=product_id, expected_version=expected_product_version
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=expected_version,
        )
        option.sort_position = sort_position
        option.version += 1
        option.updated_at = _now()
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option.reordered",
            subject_type="product_option",
            subject_id=option.id,
        )
        return option

    async def archive_option(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        expected_product_version: int,
        expected_version: int,
    ) -> ProductOption:
        parent = await self._product(
            context=context, product_id=product_id, expected_version=expected_product_version
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=expected_version,
        )
        if await self._repository.option_has_current_variants(
            context=context, product_id=product_id, option_id=option_id
        ):
            raise CatalogValidationError("Archive referencing variants before archiving the option")
        option.status = "archived"
        now = _now()
        option.archived_at = now
        option.updated_at = now
        option.version += 1
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option.archived",
            subject_type="product_option",
            subject_id=option.id,
        )
        return option

    async def list_values(
        self, *, context: StoreAccessContext, product_id: UUID, option_id: UUID
    ) -> list[ProductOptionValue]:
        await self._product(context=context, product_id=product_id)
        if (
            await self._repository.get_option(
                context=context, product_id=product_id, option_id=option_id
            )
            is None
        ):
            raise CatalogNotFoundError
        return await self._repository.list_values(
            context=context, product_id=product_id, option_id=option_id
        )

    async def create_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        payload: OptionValueCreateRequest,
    ) -> ProductOptionValue:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=payload.expected_option_version,
        )
        if (
            await self._repository.active_value_count(
                context=context, product_id=product_id, option_id=option_id
            )
            >= 100
        ):
            raise CatalogValidationError("An option can have at most 100 active values")
        value = ProductOptionValue(
            store_id=context.store_id,
            product_id=product_id,
            option_id=option_id,
            code=payload.code,
            display_name=payload.display_name,
            sort_position=payload.sort_position,
        )
        self._repository.add(value)
        option.version += 1
        option.updated_at = _now()
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option_value.created",
            subject_type="product_option_value",
            subject_id=value.id,
        )
        return value

    async def _locked_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID,
        expected_version: int,
    ) -> ProductOptionValue:
        value = await self._repository.get_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            for_update=True,
        )
        if value is None:
            raise CatalogNotFoundError
        self._check_version(value.version, expected_version)
        if value.status == "archived":
            raise CatalogConflictError
        return value

    async def update_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID,
        payload: OptionValueChangeRequest,
        action: str = "product_option_value.updated",
    ) -> ProductOptionValue:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=payload.expected_option_version,
        )
        value = await self._locked_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            expected_version=payload.expected_version,
        )
        if payload.display_name is not None:
            value.display_name = payload.display_name
        if payload.sort_position is not None:
            value.sort_position = payload.sort_position
        value.version += 1
        value.updated_at = _now()
        option.version += 1
        option.updated_at = value.updated_at
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context, action=action, subject_type="product_option_value", subject_id=value.id
        )
        return value

    async def archive_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID,
        expected_product_version: int,
        expected_option_version: int,
        expected_version: int,
    ) -> ProductOptionValue:
        parent = await self._product(
            context=context, product_id=product_id, expected_version=expected_product_version
        )
        option = await self._locked_option(
            context=context,
            product_id=product_id,
            option_id=option_id,
            expected_version=expected_option_version,
        )
        value = await self._locked_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            expected_version=expected_version,
        )
        if await self._repository.option_has_current_variants(
            context=context, product_id=product_id, option_id=option_id, value_id=value_id
        ):
            raise CatalogValidationError("Archive referencing variants before archiving the value")
        value.status = "archived"
        now = _now()
        value.archived_at = now
        value.updated_at = now
        value.version += 1
        option.version += 1
        option.updated_at = value.updated_at
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_option_value.archived",
            subject_type="product_option_value",
            subject_id=value.id,
        )
        return value

    async def reorder_value(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        option_id: UUID,
        value_id: UUID,
        expected_product_version: int,
        expected_option_version: int,
        expected_version: int,
        sort_position: int,
    ) -> ProductOptionValue:
        payload = OptionValueChangeRequest(
            expected_product_version=expected_product_version,
            expected_option_version=expected_option_version,
            expected_version=expected_version,
            sort_position=sort_position,
        )
        return await self.update_value(
            context=context,
            product_id=product_id,
            option_id=option_id,
            value_id=value_id,
            payload=payload,
            action="product_option_value.reordered",
        )

    async def _validate_selections(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        selections: list[VariantSelectionInput],
    ) -> list[tuple[UUID, UUID]]:
        options = await self._repository.list_options(context=context, product_id=product_id)
        active_ids = {row.id for row in options if row.status == "active"}
        selected_ids = [row.option_id for row in selections]
        if len(selected_ids) != len(set(selected_ids)) or set(selected_ids) != active_ids:
            raise CatalogValidationError("Select one value for every active option")
        pairs: list[tuple[UUID, UUID]] = []
        for selection in selections:
            value = await self._repository.get_value(
                context=context,
                product_id=product_id,
                option_id=selection.option_id,
                value_id=selection.value_id,
            )
            if value is None or value.status != "active":
                raise CatalogValidationError("Selected option value is unavailable")
            pairs.append((selection.option_id, selection.value_id))
        return pairs

    async def create_variant(
        self, *, context: StoreAccessContext, product_id: UUID, payload: VariantCreateRequest
    ) -> ProductVariant:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        pairs = await self._validate_selections(
            context=context, product_id=product_id, selections=payload.selections
        )
        key = combination_key(pairs)
        if await self._repository.variants_by_keys(
            context=context, product_id=product_id, keys={key}
        ):
            raise CatalogConflictError
        unit = await self._repository.get_active_unit(payload.selling_unit_code)
        if unit is None:
            raise CatalogValidationError("Selling unit is unavailable")
        validate_quantities(
            unit=unit,
            minimum=payload.minimum_quantity,
            step=payload.quantity_step,
            scale=payload.quantity_scale,
        )
        variant = ProductVariant(
            store_id=context.store_id,
            product_id=product_id,
            combination_key=key,
            sku=normalize_sku(payload.sku),
            barcode=validate_barcode(payload.barcode, payload.barcode_type),
            barcode_type=payload.barcode_type,
            status="draft",
            selling_unit_code=unit.code,
            minimum_quantity=payload.minimum_quantity,
            quantity_step=payload.quantity_step,
            quantity_scale=payload.quantity_scale,
        )
        self._repository.add(variant)
        await self._flush()
        self._repository.add_all(
            [
                ProductVariantValue(
                    store_id=context.store_id,
                    product_id=product_id,
                    variant_id=variant.id,
                    option_id=option_id,
                    value_id=value_id,
                )
                for option_id, value_id in pairs
            ]
        )
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_variant.created",
            subject_type="product_variant",
            subject_id=variant.id,
        )
        return variant

    async def _locked_variant(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        expected_version: int,
    ) -> ProductVariant:
        variant = await self._repository.get_variant(
            context=context, product_id=product_id, variant_id=variant_id, for_update=True
        )
        if variant is None:
            raise CatalogNotFoundError
        self._check_version(variant.version, expected_version)
        if variant.status == "archived":
            raise CatalogConflictError
        return variant

    async def update_variant(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        payload: VariantUpdateRequest,
    ) -> ProductVariant:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        variant = await self._locked_variant(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            expected_version=payload.expected_variant_version,
        )
        unit_code = payload.selling_unit_code or variant.selling_unit_code
        unit = await self._repository.get_active_unit(unit_code)
        if unit is None:
            raise CatalogValidationError("Selling unit is unavailable")
        minimum = (
            payload.minimum_quantity
            if payload.minimum_quantity is not None
            else variant.minimum_quantity
        )
        step = payload.quantity_step if payload.quantity_step is not None else variant.quantity_step
        scale = (
            payload.quantity_scale if payload.quantity_scale is not None else variant.quantity_scale
        )
        validate_quantities(unit=unit, minimum=minimum, step=step, scale=scale)
        if "sku" in payload.model_fields_set:
            variant.sku = normalize_sku(payload.sku)
        if "barcode" in payload.model_fields_set:
            variant.barcode = validate_barcode(payload.barcode, payload.barcode_type)
            variant.barcode_type = payload.barcode_type
        variant.selling_unit_code = unit_code
        variant.minimum_quantity = minimum
        variant.quantity_step = step
        variant.quantity_scale = scale
        variant.version += 1
        variant.updated_at = _now()
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_variant.updated",
            subject_type="product_variant",
            subject_id=variant.id,
        )
        return variant

    async def archive_variant(
        self,
        *,
        context: StoreAccessContext,
        product_id: UUID,
        variant_id: UUID,
        payload: VariantArchiveRequest,
    ) -> ProductVariant:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        variant = await self._locked_variant(
            context=context,
            product_id=product_id,
            variant_id=variant_id,
            expected_version=payload.expected_variant_version,
        )
        variant.status = "archived"
        now = _now()
        variant.archived_at = now
        variant.updated_at = now
        variant.version += 1
        self._touch(parent)
        await self._flush()
        self._audit.record_store_event(
            context=context,
            action="product_variant.archived",
            subject_type="product_variant",
            subject_id=variant.id,
        )
        return variant

    async def get_variant(self, *, context: StoreAccessContext, variant_id: UUID) -> ProductVariant:
        context.require(Permission.PRODUCT_READ)
        variant = await self._repository.get_variant(context=context, variant_id=variant_id)
        if variant is None:
            raise CatalogNotFoundError
        return variant

    async def selections(
        self, *, context: StoreAccessContext, variant_ids: set[UUID]
    ) -> dict[UUID, list[ProductVariantValue]]:
        context.require(Permission.PRODUCT_READ)
        return await self._repository.selections_for_variants(
            context=context, variant_ids=variant_ids
        )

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
        context.require(Permission.PRODUCT_READ)
        return await self._repository.search_variants(
            context=context,
            product_id=product_id,
            status=status,
            sku=normalize_sku(sku),
            barcode=barcode,
            option_value_id=option_value_id,
            selling_unit_code=selling_unit_code,
            missing_sku=missing_sku,
            missing_barcode=missing_barcode,
            after_id=after_id,
            limit=limit,
        )

    async def _combination_results(
        self, *, context: StoreAccessContext, product_id: UUID, payload: CombinationRequest
    ) -> list[CombinationResult]:
        count = 1
        for choice in payload.choices:
            count *= len(choice.value_ids)
            if count > 500:
                raise CatalogValidationError("At most 500 combinations may be requested")
        options = await self._repository.list_options(context=context, product_id=product_id)
        active_ids = {row.id for row in options if row.status == "active"}
        choices = sorted(payload.choices, key=lambda choice: choice.option_id)
        option_set_valid = {row.option_id for row in choices} == active_ids
        value_validity: dict[tuple[UUID, UUID], bool] = {}
        for choice in choices:
            for value_id in choice.value_ids:
                value = await self._repository.get_value(
                    context=context,
                    product_id=product_id,
                    option_id=choice.option_id,
                    value_id=value_id,
                )
                value_validity[(choice.option_id, value_id)] = (
                    value is not None and value.status == "active"
                )
        selections = [
            list(zip((choice.option_id for choice in choices), value_ids, strict=True))
            for value_ids in cartesian_product(*(choice.value_ids for choice in choices))
        ]
        keys = {
            combination_key(rows)
            for rows in selections
            if option_set_valid and all(value_validity[row] for row in rows)
        }
        existing = await self._repository.variants_by_keys(
            context=context, product_id=product_id, keys=keys
        )
        results: list[CombinationResult] = []
        for rows in selections:
            selection_models = [
                VariantSelectionInput(option_id=option_id, value_id=value_id)
                for option_id, value_id in rows
            ]
            if not option_set_valid:
                results.append(
                    CombinationResult(
                        selections=selection_models,
                        status="invalid",
                        reason_code="OPTION_SET_MISMATCH",
                    )
                )
            elif not all(value_validity[row] for row in rows):
                results.append(
                    CombinationResult(
                        selections=selection_models,
                        status="invalid",
                        reason_code="OPTION_VALUE_UNAVAILABLE",
                    )
                )
            else:
                found = existing.get(combination_key(rows))
                status = (
                    "missing"
                    if found is None
                    else "archived_conflict"
                    if found.status == "archived"
                    else "already_existing"
                )
                results.append(
                    CombinationResult(
                        selections=selection_models,
                        status=status,
                        variant_id=found.id if found else None,
                    )
                )
        return results

    async def preview_combinations(
        self, *, context: StoreAccessContext, product_id: UUID, payload: CombinationRequest
    ) -> CombinationPageResponse:
        parent = await self._product(context=context, product_id=product_id)
        results = await self._combination_results(
            context=context, product_id=product_id, payload=payload
        )
        return CombinationPageResponse(items=results, product_version=parent.version)

    async def generate_variants(
        self, *, context: StoreAccessContext, product_id: UUID, payload: GenerateVariantsRequest
    ) -> CombinationPageResponse:
        parent = await self._product(
            context=context,
            product_id=product_id,
            expected_version=payload.expected_product_version,
        )
        results = await self._combination_results(
            context=context, product_id=product_id, payload=payload
        )
        created = False
        for result in results:
            if result.status != "missing":
                continue
            created = True
            pairs = [(selection.option_id, selection.value_id) for selection in result.selections]
            variant = ProductVariant(
                store_id=context.store_id,
                product_id=product_id,
                combination_key=combination_key(pairs),
                status="draft",
                selling_unit_code="item",
                minimum_quantity=1,
                quantity_step=1,
                quantity_scale=0,
            )
            self._repository.add(variant)
            await self._flush()
            self._repository.add_all(
                [
                    ProductVariantValue(
                        store_id=context.store_id,
                        product_id=product_id,
                        variant_id=variant.id,
                        option_id=option_id,
                        value_id=value_id,
                    )
                    for option_id, value_id in pairs
                ]
            )
            result.status = "created"
            result.variant_id = variant.id
            self._audit.record_store_event(
                context=context,
                action="product_variant.created",
                subject_type="product_variant",
                subject_id=variant.id,
            )
        if created:
            self._touch(parent)
            await self._flush()
            self._audit.record_store_event(
                context=context,
                action="product_variants.generated",
                subject_type="product",
                subject_id=product_id,
            )
        return CombinationPageResponse(items=results, product_version=parent.version)
