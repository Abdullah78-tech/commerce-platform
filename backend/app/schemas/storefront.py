"""Strict public storefront response contracts without administrative fields."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.storefront_admin import PublicStorefrontPresentation

Availability = Literal["in_stock", "backorder", "out_of_stock"]


class PublicModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PublicCurrency(PublicModel):
    code: str
    minor_unit_count: int


class StorefrontConfiguration(PublicModel):
    name: str
    slug: str
    canonical_hostname: str
    currency: PublicCurrency
    presentation: PublicStorefrontPresentation | None = None


class PublicCategory(PublicModel):
    name: str
    slug: str
    parent_slug: str | None


class PublicCategoryPage(PublicModel):
    items: list[PublicCategory]
    next_cursor: str | None


class PublicCategoryDetail(PublicCategory):
    product_count: int


class PublicCollection(PublicModel):
    name: str
    slug: str
    description: str | None


class PublicCollectionPage(PublicModel):
    items: list[PublicCollection]
    next_cursor: str | None


class PublicCollectionDetail(PublicCollection):
    product_count: int


class PublicMedia(PublicModel):
    url: str
    alt_text: str
    width: int
    height: int
    mime_type: str
    is_primary: bool = False


class PublicPrice(PublicModel):
    amount_minor: int = Field(gt=0)
    currency_code: str
    minor_unit_count: int


class PublicProductSummary(PublicModel):
    name: str
    slug: str
    short_description: str | None
    price: PublicPrice
    primary_image: PublicMedia
    availability: Availability


class PublicProductPage(PublicModel):
    items: list[PublicProductSummary]
    next_cursor: str | None


class PublicOptionSelection(PublicModel):
    option_code: str
    option_name: str
    value_code: str
    value_name: str


class PublicVariant(PublicModel):
    id: UUID
    selections: list[PublicOptionSelection]
    price: PublicPrice
    selling_unit_code: str
    minimum_quantity: Decimal
    quantity_step: Decimal
    quantity_scale: int
    availability: Availability
    gallery: list[PublicMedia]


class PublicAttributeValue(PublicModel):
    value: str | int | bool
    choice_code: str | None = None
    choice_label: str | None = None


class PublicAttribute(PublicModel):
    code: str
    name: str
    data_type: str
    unit_code: str | None
    display_group: str
    filterable: bool
    values: list[PublicAttributeValue]


class PublicDescription(PublicModel):
    document: dict[str, object]
    plain_text: str


class PublicProductDetail(PublicModel):
    name: str
    slug: str
    short_description: str | None
    description: PublicDescription
    categories: list[PublicCategory]
    collections: list[PublicCollection]
    attributes: list[PublicAttribute]
    variants: list[PublicVariant]
    price: PublicPrice
    primary_image: PublicMedia
    gallery: list[PublicMedia]
    availability: Availability
    related_products: list[PublicProductSummary]
