"""Service-boundary validation for product specification replacements."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from app.schemas.attributes import ProductAttributeInput
from app.services.catalog_errors import CatalogValidationError

VALUE_FIELDS = (
    "short_text_value",
    "long_text_value",
    "integer_value",
    "decimal_value",
    "boolean_value",
    "date_value",
    "choice_id",
    "choice_ids",
)
MAX_VALUES = 100
MAX_INTEGER = 9_223_372_036_854_775_807
DECIMAL_SCALE = Decimal("0.000001")
DECIMAL_BOUND = Decimal("1000000000000")


def validate_replacement_values(values: list[ProductAttributeInput]) -> None:
    """Validate a complete replacement even when a caller bypasses request parsing."""
    if not isinstance(values, list) or len(values) > MAX_VALUES:
        raise CatalogValidationError("At most 100 attributes are allowed")
    attribute_ids: set[UUID] = set()
    choice_ids: set[UUID] = set()
    selection_count = 0
    for item in values:
        if not isinstance(item, ProductAttributeInput) or not isinstance(
            item.attribute_definition_id, UUID
        ):
            raise CatalogValidationError("Invalid attribute value")
        if item.attribute_definition_id in attribute_ids:
            raise CatalogValidationError("Duplicate attribute IDs")
        attribute_ids.add(item.attribute_definition_id)
        present = [field for field in VALUE_FIELDS if getattr(item, field) is not None]
        if len(present) != 1:
            raise CatalogValidationError("Exactly one typed value is required")
        if present[0] == "choice_ids":
            choices = item.choice_ids
            if not isinstance(choices, list) or not choices or len(choices) > MAX_VALUES:
                raise CatalogValidationError("Invalid multiple-choice selection")
            selection_count += len(choices)
        else:
            choices = [item.choice_id] if present[0] == "choice_id" else []
            selection_count += 1
        for choice_id in choices:
            if not isinstance(choice_id, UUID):
                raise CatalogValidationError("Invalid choice ID")
            if choice_id in choice_ids:
                raise CatalogValidationError("Duplicate choice IDs")
            choice_ids.add(choice_id)
    if selection_count > MAX_VALUES:
        raise CatalogValidationError("At most 100 values or selections are allowed")


def typed_field(item: ProductAttributeInput, data_type: str) -> tuple[str, Any]:
    """Return the one value field only if it matches the stored definition type."""
    field = (
        "choice_ids"
        if data_type == "multiple_choice"
        else "choice_id"
        if data_type == "single_choice"
        else f"{data_type}_value"
    )
    if field not in VALUE_FIELDS:
        raise CatalogValidationError("Attribute value has the wrong type")
    present = [name for name in VALUE_FIELDS if getattr(item, name) is not None]
    if present != [field]:
        raise CatalogValidationError("Attribute value has the wrong type")
    value = getattr(item, field)
    if field in {"short_text_value", "long_text_value"}:
        limit = 500 if field == "short_text_value" else 10000
        valid = type(value) is str and 0 < len(value) <= limit
    elif field == "integer_value":
        valid = type(value) is int and -MAX_INTEGER - 1 <= value <= MAX_INTEGER
    elif field == "decimal_value":
        valid = isinstance(value, Decimal) and value.is_finite()
        if valid:
            try:
                valid = abs(value) < DECIMAL_BOUND and value == value.quantize(DECIMAL_SCALE)
            except InvalidOperation:
                valid = False
    elif field == "boolean_value":
        valid = type(value) is bool
    elif field == "date_value":
        valid = type(value) is date
    elif field == "choice_id":
        valid = isinstance(value, UUID)
    else:
        valid = (
            isinstance(value, list)
            and 0 < len(value) <= MAX_VALUES
            and all(isinstance(choice_id, UUID) for choice_id in value)
            and len(value) == len(set(value))
        )
    if not valid:
        raise CatalogValidationError("Attribute value has the wrong type")
    return field, value
