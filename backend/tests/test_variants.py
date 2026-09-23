from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.api.v1.routes.variants import router
from app.models.selling_unit import SellingUnit
from app.schemas.variants import CombinationRequest, OptionValuesChoice, VariantCreateRequest
from app.services.catalog_errors import CatalogValidationError
from app.services.variant_rules import (
    combination_key,
    decode_variant_cursor,
    encode_variant_cursor,
    normalize_sku,
    validate_barcode,
    validate_quantities,
)


def test_combination_key_is_order_independent_and_default_is_empty() -> None:
    first, second, value_one, value_two = (uuid4() for _ in range(4))
    selections = [(first, value_one), (second, value_two)]
    assert combination_key(selections) == combination_key(list(reversed(selections)))
    assert combination_key([]) == ""


def test_sku_and_barcode_normalization_and_validation() -> None:
    assert normalize_sku("  black-m ") == "BLACK-M"
    assert validate_barcode("00000000", "gtin") == "00000000"
    assert validate_barcode(" ab-12 ", "custom") == "AB-12"
    for barcode, kind in (("00000001", "gtin"), ("123", "gtin"), ("bad space", "custom")):
        with pytest.raises(CatalogValidationError):
            validate_barcode(barcode, kind)
    with pytest.raises(CatalogValidationError):
        normalize_sku("bad space")


def test_quantity_precision_and_unit_dimension() -> None:
    item = SellingUnit(code="item", dimension="count", max_quantity_scale=0, label_key="item")
    meter = SellingUnit(code="meter", dimension="length", max_quantity_scale=6, label_key="meter")
    validate_quantities(unit=item, minimum=Decimal("1"), step=Decimal("1"), scale=0)
    validate_quantities(unit=meter, minimum=Decimal("0.25"), step=Decimal("0.125"), scale=3)
    for unit, minimum, step, scale in (
        (item, Decimal("0.5"), Decimal("1"), 1),
        (meter, Decimal("0.1234"), Decimal("0.01"), 2),
        (meter, Decimal("1"), Decimal("0"), 0),
        (meter, Decimal("1"), Decimal("1"), 7),
    ):
        with pytest.raises(CatalogValidationError):
            validate_quantities(unit=unit, minimum=minimum, step=step, scale=scale)


def test_variant_cursor_binds_filters_and_rejects_malformed_values() -> None:
    item_id = uuid4()
    filters: dict[str, str | bool | None] = {"store_id": str(uuid4()), "missing_sku": True}
    cursor = encode_variant_cursor(item_id, filters)
    assert decode_variant_cursor(cursor, filters) == item_id
    with pytest.raises(ValueError, match="Invalid cursor"):
        decode_variant_cursor(cursor, {**filters, "missing_sku": False})
    for malformed in ("a", "_w", "invalid", cursor + "!"):
        with pytest.raises(ValueError, match="Invalid cursor"):
            decode_variant_cursor(malformed, filters)


def test_request_limits_reject_invalid_input_before_database_access() -> None:
    with pytest.raises(ValidationError):
        VariantCreateRequest(expected_product_version=1, quantity_scale=7)
    with pytest.raises(ValidationError):
        VariantCreateRequest(expected_product_version=1, barcode="00000000")
    with pytest.raises(ValidationError):
        CombinationRequest(choices=[OptionValuesChoice(option_id=uuid4(), value_ids=[])])


def test_phase_3da_routes_exist_without_activation_or_prices() -> None:
    paths = {route.path for route in router.routes if isinstance(route, APIRoute)}
    assert "/admin/stores/{store_id}/products/{product_id}/variants/generate" in paths
    assert "/admin/stores/{store_id}/products/{product_id}/variants/preview" in paths
    assert "/admin/stores/{store_id}/variants" in paths
    assert "/admin/stores/{store_id}/selling-units" in paths
    assert all("/activate" not in path and "/prices" not in path for path in paths)
