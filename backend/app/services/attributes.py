import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.repositories.attributes import AttributeRepository
from app.repositories.catalog import CatalogRepository
from app.schemas.attributes import (
    AttributeCreateRequest,
    AttributeResponse,
    AttributeUpdateRequest,
    ChoiceCreateRequest,
    ChoiceUpdateRequest,
    DescriptionResponse,
    ReplaceProductAttributesRequest,
    ReplaceTemplateRequest,
    ResolvedAttributeResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.attribute_value_rules import typed_field, validate_replacement_values
from app.services.audit import AuditService
from app.services.catalog_errors import (
    CatalogConflictError,
    CatalogNotFoundError,
    CatalogValidationError,
)
from app.services.description_document import validate_document


def _now() -> datetime:
    return datetime.now(UTC)


def _code(value: str) -> str:
    normalized = re.sub(r"[\s_]+", "-", value.strip().lower())
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", normalized):
        raise CatalogValidationError("Invalid attribute code")
    return normalized


def _name(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise CatalogValidationError("Name cannot be empty")
    return normalized


class AttributeService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AttributeRepository(session)
        self.catalog = CatalogRepository(session)
        self.audit = AuditService(session)

    async def _store(self, context: StoreAccessContext) -> None:
        if not await self.catalog.lock_active_store(context=context):
            raise CatalogNotFoundError

    async def _flush(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as error:
            raise CatalogConflictError from error

    def _event(self, context: StoreAccessContext, action: str, kind: str, id: UUID) -> None:
        self.audit.record_store_event(
            context=context, action=action, subject_type=kind, subject_id=id
        )

    async def _definition(
        self, context: StoreAccessContext, id: UUID, *, lock: bool = False
    ) -> AttributeDefinition:
        row = await self.repo.definition(context.store_id, id, lock=lock)
        if row is None:
            raise CatalogNotFoundError
        return row

    async def _product(
        self,
        context: StoreAccessContext,
        id: UUID,
        *,
        lock: bool = False,
        expected_version: int | None = None,
    ) -> Product:
        row = await self.catalog.get_product(context=context, product_id=id, for_update=lock)
        if row is None:
            raise CatalogNotFoundError
        if expected_version is not None:
            if row.version != expected_version:
                raise CatalogConflictError
            if row.status == "archived":
                raise CatalogValidationError("Archived products cannot be edited")
        return row

    async def list_definitions(
        self,
        context: StoreAccessContext,
        *,
        limit: int,
        cursor: UUID | None,
        search: str | None,
    ) -> list[AttributeDefinition]:
        context.require(Permission.PRODUCT_READ)
        return await self.repo.definitions(
            context.store_id, cursor=cursor, limit=limit + 1, search=search
        )

    async def get_definition(self, context: StoreAccessContext, id: UUID) -> AttributeDefinition:
        context.require(Permission.PRODUCT_READ)
        return await self._definition(context, id)

    async def create_definition(
        self, context: StoreAccessContext, payload: AttributeCreateRequest
    ) -> AttributeDefinition:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        unit = _code(payload.unit_code) if payload.unit_code is not None else None
        if unit is not None and payload.data_type not in {"integer", "decimal"}:
            raise CatalogValidationError("Units require a numeric attribute")
        row = AttributeDefinition(
            store_id=context.store_id,
            code=_code(payload.code),
            name=_name(payload.name),
            help_text=payload.help_text,
            data_type=payload.data_type,
            unit_code=unit,
            created_by_user_id=context.principal_user_id,
        )
        self.repo.add(row)
        await self._flush()
        self._event(context, "attribute.created", "attribute_definition", row.id)
        return row

    async def update_definition(
        self, context: StoreAccessContext, id: UUID, payload: AttributeUpdateRequest
    ) -> AttributeDefinition:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        row = await self._definition(context, id, lock=True)
        if row.version != payload.expected_version:
            raise CatalogConflictError
        if row.status == "archived":
            raise CatalogValidationError("Archived definitions cannot be updated")
        name = (
            _name(payload.name)
            if "name" in payload.model_fields_set and payload.name is not None
            else row.name
        )
        help_text = payload.help_text if "help_text" in payload.model_fields_set else row.help_text
        if name == row.name and help_text == row.help_text:
            return row
        row.name, row.help_text = name, help_text
        row.version += 1
        row.updated_at = _now()
        self._event(context, "attribute.updated", "attribute_definition", row.id)
        return row

    async def archive_definition(
        self, context: StoreAccessContext, id: UUID, expected_version: int
    ) -> AttributeDefinition:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        row = await self._definition(context, id, lock=True)
        if row.version != expected_version or row.status == "archived":
            raise CatalogConflictError
        assigned = await self.session.scalar(
            select(CategoryAttributeAssignment.id)
            .where(
                CategoryAttributeAssignment.store_id == context.store_id,
                CategoryAttributeAssignment.attribute_definition_id == id,
                CategoryAttributeAssignment.removed_at.is_(None),
            )
            .limit(1)
        )
        if assigned is not None:
            raise CatalogValidationError("Remove category template assignments first")
        active_value = await self.session.scalar(
            select(ProductAttributeValue.id)
            .join(
                Product,
                (Product.store_id == ProductAttributeValue.store_id)
                & (Product.id == ProductAttributeValue.product_id),
            )
            .where(
                ProductAttributeValue.store_id == context.store_id,
                ProductAttributeValue.attribute_definition_id == id,
                ProductAttributeValue.removed_at.is_(None),
                Product.status == "active",
            )
            .limit(1)
        )
        if active_value is not None:
            raise CatalogValidationError("Active products still use this attribute")
        row.status = "archived"
        row.archived_at = row.updated_at = _now()
        row.version += 1
        self._event(context, "attribute.archived", "attribute_definition", row.id)
        return row

    async def list_choices(
        self,
        context: StoreAccessContext,
        definition_id: UUID,
        *,
        limit: int,
        cursor: tuple[int, UUID] | None,
    ) -> list[AttributeChoice]:
        context.require(Permission.PRODUCT_READ)
        await self._definition(context, definition_id)
        return await self.repo.choices(
            context.store_id, definition_id, limit=limit + 1, cursor=cursor
        )

    async def create_choice(
        self, context: StoreAccessContext, definition_id: UUID, payload: ChoiceCreateRequest
    ) -> AttributeChoice:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        definition = await self._definition(context, definition_id, lock=True)
        if definition.status != "active" or definition.data_type not in {
            "single_choice",
            "multiple_choice",
        }:
            raise CatalogValidationError("Definition cannot receive choices")
        row = AttributeChoice(
            store_id=context.store_id,
            attribute_definition_id=definition_id,
            choice_type=definition.data_type,
            code=_code(payload.code),
            label=_name(payload.label),
            sort_position=payload.sort_position,
        )
        self.repo.add(row)
        await self._flush()
        self._event(context, "attribute_choice.created", "attribute_choice", row.id)
        return row

    async def change_choice(
        self,
        context: StoreAccessContext,
        definition_id: UUID,
        choice_id: UUID,
        payload: ChoiceUpdateRequest | None,
        expected_version: int | None = None,
    ) -> AttributeChoice:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        definition = await self._definition(context, definition_id, lock=True)
        row = await self.repo.choice(context.store_id, definition_id, choice_id, lock=True)
        if row is None:
            raise CatalogNotFoundError
        version = payload.expected_version if payload else expected_version
        if row.version != version or row.status == "archived":
            raise CatalogConflictError
        if definition.status == "archived":
            raise CatalogValidationError("Archived definitions cannot be changed")
        if payload is None:
            active_reference = await self.session.scalar(
                select(ProductAttributeValue.id)
                .join(
                    Product,
                    (Product.store_id == ProductAttributeValue.store_id)
                    & (Product.id == ProductAttributeValue.product_id),
                )
                .where(
                    ProductAttributeValue.store_id == context.store_id,
                    ProductAttributeValue.attribute_definition_id == definition_id,
                    ProductAttributeValue.choice_id == choice_id,
                    ProductAttributeValue.removed_at.is_(None),
                    Product.status == "active",
                )
                .limit(1)
            )
            if active_reference is not None:
                raise CatalogValidationError("Active products still use this choice")
            row.status = "archived"
            row.archived_at = _now()
            action = "attribute_choice.archived"
        else:
            label = _name(payload.label) if payload.label is not None else row.label
            position = (
                payload.sort_position if payload.sort_position is not None else row.sort_position
            )
            if label == row.label and position == row.sort_position:
                return row
            row.label, row.sort_position = label, position
            action = "attribute_choice.updated"
        row.version += 1
        row.updated_at = _now()
        self._event(context, action, "attribute_choice", row.id)
        return row

    async def category_template(
        self, context: StoreAccessContext, category_id: UUID
    ) -> tuple[int, list[CategoryAttributeAssignment]]:
        context.require(Permission.PRODUCT_READ)
        category = await self.catalog.get_category(context=context, category_id=category_id)
        if category is None:
            raise CatalogNotFoundError
        return category.version, await self.repo.assignments(context.store_id, category_id)

    async def replace_template(
        self, context: StoreAccessContext, category_id: UUID, payload: ReplaceTemplateRequest
    ) -> tuple[int, list[CategoryAttributeAssignment]]:
        context.require(Permission.PRODUCT_MANAGE)
        await self._store(context)
        category = await self.catalog.get_category(
            context=context, category_id=category_id, for_update=True
        )
        if category is None:
            raise CatalogNotFoundError
        if category.version != payload.expected_version:
            raise CatalogConflictError
        if category.status == "archived" and payload.assignments:
            raise CatalogValidationError("Archived categories cannot receive attributes")
        ids = {item.attribute_definition_id for item in payload.assignments}
        definitions = await self.repo.definitions_by_ids(context.store_id, ids, lock=True)
        if set(definitions) != ids or any(row.status != "active" for row in definitions.values()):
            raise CatalogValidationError("One or more attributes are unavailable")
        for item in payload.assignments:
            if item.display_group != item.display_group.strip():
                raise CatalogValidationError("Display group must be trimmed")
            if (
                item.filterable
                and definitions[item.attribute_definition_id].data_type == "long_text"
            ):
                raise CatalogValidationError("Long text cannot be filterable")
            if item.searchable and definitions[item.attribute_definition_id].data_type not in {
                "short_text",
                "long_text",
                "single_choice",
                "multiple_choice",
            }:
                raise CatalogValidationError("Only text and choices can be searchable")
        required_ids = {
            item.attribute_definition_id for item in payload.assignments if item.required
        }
        if required_ids:
            active_products = await self.session.scalars(
                select(ProductCategoryAssignment.product_id)
                .join(
                    Product,
                    (Product.store_id == ProductCategoryAssignment.store_id)
                    & (Product.id == ProductCategoryAssignment.product_id),
                )
                .where(
                    ProductCategoryAssignment.store_id == context.store_id,
                    ProductCategoryAssignment.category_id == category_id,
                    ProductCategoryAssignment.removed_at.is_(None),
                    Product.status == "active",
                )
            )
            for active_id in active_products:
                present_ids = {
                    value.attribute_definition_id
                    for value in await self.repo.values(context.store_id, active_id)
                }
                if required_ids - present_ids:
                    raise CatalogValidationError(
                        "Active products must have required attributes before template changes"
                    )
        current = await self.repo.assignments(context.store_id, category_id)
        requested = {item.attribute_definition_id: item for item in payload.assignments}
        fields = (
            "required",
            "filterable",
            "searchable",
            "comparable",
            "display_group",
            "sort_position",
        )
        unchanged = len(current) == len(requested) and all(
            row.attribute_definition_id in requested
            and all(
                getattr(row, field) == getattr(requested[row.attribute_definition_id], field)
                for field in fields
            )
            for row in current
        )
        if unchanged:
            return category.version, current
        now = _now()
        for row in current:
            row.removed_at = now
        await self._flush()
        for item in payload.assignments:
            self.repo.add(
                CategoryAttributeAssignment(
                    store_id=context.store_id,
                    category_id=category_id,
                    **item.model_dump(),
                )
            )
        category.version += 1
        category.updated_at = now
        await self._flush()
        self._event(context, "category.attributes_changed", "category", category_id)
        return category.version, await self.repo.assignments(context.store_id, category_id)

    async def resolved_attributes(
        self, context: StoreAccessContext, product_id: UUID
    ) -> list[ResolvedAttributeResponse]:
        context.require(Permission.PRODUCT_READ)
        await self._product(context, product_id)
        assignments = await self.repo.product_assignments(context.store_id, product_id)
        ids = {row.attribute_definition_id for _, row in assignments}
        definitions = await self.repo.definitions_by_ids(context.store_id, ids)
        merged: dict[UUID, tuple[CategoryAttributeAssignment, bool, bool, bool, bool]] = {}
        for _, row in assignments:
            if row.attribute_definition_id not in merged:
                merged[row.attribute_definition_id] = (
                    row,
                    row.required,
                    row.filterable,
                    row.searchable,
                    row.comparable,
                )
            else:
                original, required, filterable, searchable, comparable = merged[
                    row.attribute_definition_id
                ]
                merged[row.attribute_definition_id] = (
                    original,
                    required or row.required,
                    filterable or row.filterable,
                    searchable or row.searchable,
                    comparable or row.comparable,
                )
        result: list[ResolvedAttributeResponse] = []
        for id, (first, required, filterable, searchable, comparable) in merged.items():
            definition = definitions[id]
            result.append(
                ResolvedAttributeResponse(
                    attribute=AttributeResponse.model_validate(definition),
                    required=required,
                    filterable=filterable,
                    searchable=searchable,
                    comparable=comparable,
                    display_group=first.display_group,
                    sort_position=first.sort_position,
                )
            )
        return result

    async def product_values(
        self, context: StoreAccessContext, product_id: UUID
    ) -> tuple[int, list[ProductAttributeValue]]:
        context.require(Permission.PRODUCT_READ)
        product = await self._product(context, product_id)
        return product.version, await self.repo.values(context.store_id, product_id)

    async def replace_product_values(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        payload: ReplaceProductAttributesRequest,
    ) -> tuple[int, list[ProductAttributeValue]]:
        context.require(Permission.PRODUCT_MANAGE)
        validate_replacement_values(payload.values)
        await self._store(context)
        product = await self._product(
            context, product_id, lock=True, expected_version=payload.expected_version
        )
        resolved = await self.resolved_attributes(context, product_id)
        applicable = {item.attribute.id: item for item in resolved}
        requested_ids = {item.attribute_definition_id for item in payload.values}
        if any(item.required and id not in requested_ids for id, item in applicable.items()):
            raise CatalogValidationError("Required attributes are missing")
        if not requested_ids <= set(applicable):
            raise CatalogValidationError("Attribute is not assigned to a product category")
        definitions = await self.repo.definitions_by_ids(context.store_id, requested_ids, lock=True)
        if set(definitions) != requested_ids:
            raise CatalogValidationError("One or more attributes are unavailable")
        prepared: list[tuple[UUID, str, dict[str, Any]]] = []
        archived_choice = False
        for item in payload.values:
            definition = definitions[item.attribute_definition_id]
            field, value = typed_field(item, definition.data_type)
            if field == "choice_ids":
                choices = await self.repo.choices_by_ids(
                    context.store_id, definition.id, set(value)
                )
                if len(choices) != len(value):
                    raise CatalogValidationError("One or more choices are unavailable")
                archived_choice = archived_choice or any(
                    choice.status != "active" for choice in choices.values()
                )
                for position, choice_id in enumerate(value):
                    prepared.append(
                        (
                            definition.id,
                            definition.data_type,
                            {"choice_id": choice_id, "sort_position": position},
                        )
                    )
            elif field == "choice_id":
                choice = await self.repo.choice(context.store_id, definition.id, value)
                if choice is None:
                    raise CatalogValidationError("Choice is unavailable")
                archived_choice = archived_choice or choice.status != "active"
                prepared.append(
                    (definition.id, definition.data_type, {"choice_id": value, "sort_position": 0})
                )
            else:
                prepared.append(
                    (definition.id, definition.data_type, {field: value, "sort_position": 0})
                )
        if any(definition.status != "active" for definition in definitions.values()):
            raise CatalogValidationError("Archived attributes cannot receive values")
        if archived_choice:
            raise CatalogValidationError("Archived choices cannot receive values")
        current = await self.repo.values(context.store_id, product_id)

        def signature(id: UUID, kind: str, data: Mapping[str, Any]) -> tuple:
            return (
                id,
                kind,
                data.get("short_text_value"),
                data.get("long_text_value"),
                data.get("integer_value"),
                data.get("decimal_value"),
                data.get("boolean_value"),
                data.get("date_value"),
                data.get("choice_id"),
                data.get("sort_position"),
            )

        old = [
            signature(row.attribute_definition_id, row.value_type, row.__dict__) for row in current
        ]
        new = [signature(id, kind, data) for id, kind, data in prepared]
        if old == sorted(new, key=lambda item: (item[0], item[-1], item[-2] or UUID(int=0))):
            return product.version, current
        now = _now()
        for row in current:
            row.removed_at = now
        await self._flush()
        for id, kind, data in prepared:
            self.repo.add(
                ProductAttributeValue(
                    store_id=context.store_id,
                    product_id=product_id,
                    attribute_definition_id=id,
                    value_type=kind,
                    **data,
                )
            )
        product.version += 1
        product.updated_at = now
        await self._flush()
        self._event(context, "product.attributes_changed", "product", product_id)
        return product.version, await self.repo.values(context.store_id, product_id)

    async def description(
        self, context: StoreAccessContext, product_id: UUID
    ) -> DescriptionResponse:
        context.require(Permission.PRODUCT_READ)
        product = await self._product(context, product_id)
        row = await self.repo.description(context.store_id, product_id)
        return DescriptionResponse(
            product_id=product_id,
            product_version=product.version,
            schema_version=1,
            document=row.document if row else {"type": "doc", "content": []},
            plain_text=row.plain_text if row else "",
        )

    async def update_description(
        self,
        context: StoreAccessContext,
        product_id: UUID,
        expected_version: int,
        document: dict[str, Any],
    ) -> DescriptionResponse:
        context.require(Permission.PRODUCT_MANAGE)
        normalized, plain = validate_document(document)
        await self._store(context)
        product = await self._product(
            context, product_id, lock=True, expected_version=expected_version
        )
        row = await self.repo.description(context.store_id, product_id)
        if row is None and normalized == {"type": "doc", "content": []} and not product.description:
            return DescriptionResponse(
                product_id=product_id,
                product_version=product.version,
                schema_version=1,
                document=normalized,
                plain_text="",
            )
        if row is not None and row.document == normalized:
            return DescriptionResponse(
                product_id=product_id,
                product_version=product.version,
                schema_version=1,
                document=row.document,
                plain_text=row.plain_text,
            )
        if row is None:
            row = ProductDescription(
                store_id=context.store_id,
                product_id=product_id,
                document=normalized,
                schema_version=1,
                plain_text=plain,
            )
            self.repo.add(row)
        else:
            row.document = normalized
            row.plain_text = plain
            row.updated_at = _now()
        product.description = plain
        product.version += 1
        product.updated_at = _now()
        await self._flush()
        self._event(context, "product.description_changed", "product", product_id)
        return DescriptionResponse(
            product_id=product_id,
            product_version=product.version,
            schema_version=1,
            document=normalized,
            plain_text=plain,
        )
