import asyncio
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.api.v1.routes.pricing import _pricing_call, router
from app.schemas.pricing import (
    ReadinessBlocker,
    ReadinessBlockerCode,
    ReadinessResponse,
    VariantPriceBulkEntry,
    VariantPriceBulkRequest,
    VariantPriceCreateRequest,
)
from app.services.readiness import ReadinessConflictError


def test_money_requests_require_positive_strict_integer_minor_units() -> None:
    price_list_id = uuid4()
    assert VariantPriceCreateRequest(price_list_id=price_list_id, amount_minor=1).amount_minor == 1
    for invalid in (0, -1, 1.25, "100", True):
        with pytest.raises(ValidationError):
            VariantPriceCreateRequest.model_validate(
                {"price_list_id": price_list_id, "amount_minor": invalid}
            )
    for untrusted_field in ("store_id", "actor_id", "product_id", "product_variant_id"):
        with pytest.raises(ValidationError):
            VariantPriceCreateRequest.model_validate(
                {
                    "price_list_id": price_list_id,
                    "amount_minor": 100,
                    untrusted_field: uuid4(),
                }
            )


def test_bulk_pricing_is_bounded_and_rejects_duplicate_pairs() -> None:
    entries = [
        VariantPriceBulkEntry(
            variant_id=uuid4(),
            price_list_id=uuid4(),
            amount_minor=index + 1,
        )
        for index in range(500)
    ]
    assert len(VariantPriceBulkRequest(entries=entries).entries) == 500
    with pytest.raises(ValidationError):
        VariantPriceBulkRequest(
            entries=entries
            + [VariantPriceBulkEntry(variant_id=uuid4(), price_list_id=uuid4(), amount_minor=501)]
        )
    with pytest.raises(ValidationError, match="pairs must be unique"):
        VariantPriceBulkRequest(entries=[entries[0], entries[0]])


def test_phase_3db_routes_and_stable_readiness_codes_exist() -> None:
    paths = {route.path for route in router.routes if isinstance(route, APIRoute)}
    assert {
        "/admin/stores/{store_id}/products/{product_id}/variants/{variant_id}/prices",
        "/admin/stores/{store_id}/products/{product_id}/variants/{variant_id}/prices/{price_id}",
        "/admin/stores/{store_id}/products/{product_id}/variant-prices",
        "/admin/stores/{store_id}/products/{product_id}/variant-prices/bulk",
        "/admin/stores/{store_id}/products/{product_id}/variants/{variant_id}/readiness",
        "/admin/stores/{store_id}/products/{product_id}/variants/{variant_id}/activate",
        "/admin/stores/{store_id}/products/{product_id}/readiness",
        "/admin/stores/{store_id}/products/{product_id}/activate",
    } <= paths
    assert ReadinessBlockerCode.DEFAULT_PRICE_MISSING == "DEFAULT_PRICE_MISSING"
    assert ReadinessBlockerCode.NO_ACTIVE_SELLABLE_VARIANT == ("NO_ACTIVE_SELLABLE_VARIANT")


def test_stale_activation_maps_to_structured_http_conflict() -> None:
    product_id = uuid4()
    readiness = ReadinessResponse(
        ready=False,
        blockers=[
            ReadinessBlocker(
                code=ReadinessBlockerCode.STALE_VERSION,
                message="Reload the product before activating it.",
                product_id=product_id,
            )
        ],
        product_version=3,
    )

    async def stale_operation() -> None:
        raise ReadinessConflictError(readiness)

    with pytest.raises(HTTPException) as conflict:
        asyncio.run(_pricing_call(stale_operation))
    assert conflict.value.status_code == 409
    detail = cast(dict[str, Any], conflict.value.detail)
    assert detail["blockers"][0]["code"] == "STALE_VERSION"
