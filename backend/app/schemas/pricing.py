from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.schemas.catalog import ProductResponse
from app.schemas.variants import VariantResponse

AmountMinor = Annotated[StrictInt, Field(gt=0, le=9_223_372_036_854_775_807)]


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VariantPriceCreateRequest(StrictRequest):
    price_list_id: UUID
    amount_minor: AmountMinor


class VariantPriceUpdateRequest(StrictRequest):
    expected_version: int = Field(ge=1)
    amount_minor: AmountMinor


class VariantPriceBulkEntry(StrictRequest):
    variant_id: UUID
    price_list_id: UUID
    amount_minor: AmountMinor
    expected_version: int | None = Field(default=None, ge=1)


class VariantPriceBulkRequest(StrictRequest):
    entries: list[VariantPriceBulkEntry] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def reject_duplicate_pairs(self) -> Self:
        pairs = [(entry.variant_id, entry.price_list_id) for entry in self.entries]
        if len(pairs) != len(set(pairs)):
            raise ValueError("Variant and price-list pairs must be unique")
        return self


class VariantPriceResponse(BaseModel):
    id: UUID
    product_id: UUID
    product_variant_id: UUID
    price_list_id: UUID
    currency_code: str
    currency_minor_unit: int
    amount_minor: int
    version: int
    created_at: datetime
    updated_at: datetime


class VariantPricePageResponse(BaseModel):
    items: list[VariantPriceResponse]


class VariantPriceBulkResponse(BaseModel):
    items: list[VariantPriceResponse]
    changed_count: int


class ReadinessBlockerCode(StrEnum):
    PRODUCT_MISSING = "PRODUCT_MISSING"
    PRODUCT_ARCHIVED = "PRODUCT_ARCHIVED"
    VARIANT_MISSING = "VARIANT_MISSING"
    VARIANT_ARCHIVED = "VARIANT_ARCHIVED"
    VARIANT_SKU_MISSING = "VARIANT_SKU_MISSING"
    OPTION_SELECTION_INCOMPLETE = "OPTION_SELECTION_INCOMPLETE"
    OPTION_SELECTION_DUPLICATE = "OPTION_SELECTION_DUPLICATE"
    OPTION_UNAVAILABLE = "OPTION_UNAVAILABLE"
    OPTION_VALUE_UNAVAILABLE = "OPTION_VALUE_UNAVAILABLE"
    COMBINATION_INVALID = "COMBINATION_INVALID"
    OWNERSHIP_INVALID = "OWNERSHIP_INVALID"
    STORE_CURRENCY_NOT_INITIALIZED = "STORE_CURRENCY_NOT_INITIALIZED"
    DEFAULT_PRICE_LIST_MISSING = "DEFAULT_PRICE_LIST_MISSING"
    DEFAULT_PRICE_LIST_INACTIVE = "DEFAULT_PRICE_LIST_INACTIVE"
    DEFAULT_PRICE_MISSING = "DEFAULT_PRICE_MISSING"
    DEFAULT_PRICE_NOT_POSITIVE = "DEFAULT_PRICE_NOT_POSITIVE"
    SELLING_UNIT_INVALID = "SELLING_UNIT_INVALID"
    NO_VARIANTS = "NO_VARIANTS"
    NO_ELIGIBLE_VARIANT = "NO_ELIGIBLE_VARIANT"
    NO_ACTIVE_SELLABLE_VARIANT = "NO_ACTIVE_SELLABLE_VARIANT"
    REQUIRED_ATTRIBUTES_MISSING = "REQUIRED_ATTRIBUTES_MISSING"
    ATTRIBUTE_VALUE_UNAVAILABLE = "ATTRIBUTE_VALUE_UNAVAILABLE"
    PRODUCT_MEDIA_MISSING = "PRODUCT_MEDIA_MISSING"
    PRODUCT_MEDIA_UNAVAILABLE = "PRODUCT_MEDIA_UNAVAILABLE"
    STALE_VERSION = "STALE_VERSION"


class ReadinessBlocker(BaseModel):
    code: ReadinessBlockerCode
    message: str
    product_id: UUID | None = None
    variant_id: UUID | None = None


class ReadinessResponse(BaseModel):
    ready: bool
    blockers: list[ReadinessBlocker]
    product_version: int | None = None
    variant_version: int | None = None


class VariantActivationRequest(StrictRequest):
    expected_product_version: int = Field(ge=1)
    expected_variant_version: int = Field(ge=1)


class ProductActivationRequest(StrictRequest):
    expected_version: int = Field(ge=1)


class VariantActivationResponse(BaseModel):
    variant: VariantResponse
    product_version: int


class ProductActivationResponse(BaseModel):
    product: ProductResponse
