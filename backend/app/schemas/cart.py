"""Strict public contracts for anonymous storefront carts."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

CouponCode = Annotated[str, StringConstraints(min_length=3, max_length=64)]
_COUPON = re.compile(r"[A-Z0-9][A-Z0-9_-]{2,63}\Z")


class CartModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CartVersionRequest(CartModel):
    version: int = Field(ge=1)


class AddCartItemRequest(CartVersionRequest):
    variant_id: UUID
    quantity: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=18, decimal_places=6)


class ChangeCartItemRequest(CartVersionRequest):
    quantity: Decimal = Field(gt=0, le=Decimal("1000000"), max_digits=18, decimal_places=6)


class ApplyCartCouponRequest(CartVersionRequest):
    coupon_code: CouponCode

    @field_validator("coupon_code")
    @classmethod
    def normalize_coupon(cls, value: str) -> str:
        normalized = value.strip().upper()
        if _COUPON.fullmatch(normalized) is None:
            raise ValueError("Coupon code format is invalid")
        return normalized


class CartImage(CartModel):
    url: str = Field(min_length=1, max_length=200)
    alt: str = Field(min_length=1, max_length=300)
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: int = Field(ge=1, le=4096)
    height: int = Field(ge=1, le=4096)


class CartSelectedOption(CartModel):
    name: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=120)


class CartDiscountAllocation(CartModel):
    kind: Literal["promotion"]
    amount_minor: int = Field(ge=0)


class CartLineResponse(CartModel):
    id: UUID
    product_slug: str = Field(min_length=1, max_length=160)
    product_name: str = Field(min_length=1, max_length=250)
    variant_name: str = Field(min_length=1, max_length=250)
    selected_options: list[CartSelectedOption] = Field(max_length=50)
    primary_image: CartImage
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=6)
    unit_price_minor: int = Field(gt=0)
    subtotal_minor: int = Field(ge=0)
    discounts: list[CartDiscountAllocation] = Field(max_length=20)
    discount_minor: int = Field(ge=0)
    total_minor: int = Field(ge=0)
    availability: Literal["in_stock", "backorder", "unavailable"]
    reservation_expires_at: datetime | None


class CartPromotionApplication(CartModel):
    kind: Literal["percentage", "fixed_amount", "buy_x_get_y"]
    discount_minor: int = Field(gt=0)
    discounted_units: int = Field(gt=0)


class CartResponse(CartModel):
    status: Literal["active"]
    version: int = Field(ge=1)
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    coupon_code: str | None = Field(default=None, min_length=3, max_length=64)
    lines: list[CartLineResponse] = Field(max_length=100)
    subtotal_minor: int = Field(ge=0)
    discount_minor: int = Field(ge=0)
    total_minor: int = Field(ge=0)
    promotions: list[CartPromotionApplication] = Field(max_length=20)
    expires_at: datetime


class CartCleanupResult(CartModel):
    reservations_expired: int = Field(ge=0)
    carts_expired: int = Field(ge=0)
