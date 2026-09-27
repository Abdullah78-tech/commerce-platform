"""Strict promotion administration and deterministic preview contracts."""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

MAX_MINOR_AMOUNT = 9_000_000_000_000_000_000
MAX_CART_QUANTITY = 100_000
PromotionType = Literal["percentage", "fixed_amount", "buy_x_get_y"]
PromotionStatus = Literal["draft", "active", "suspended", "archived"]
ScopeType = Literal["product", "variant", "category", "collection"]
ScopeRole = Literal["qualifying", "reward"]
EligibilityMode = Literal["store_wide", "scoped"]
RewardScopeMode = Literal["qualifying", "explicit"]
MinorAmount = Annotated[StrictInt, Field(ge=0, le=MAX_MINOR_AMOUNT)]
COUPON_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,63}$")


class StrictPromotionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("Timestamp must be timezone-aware UTC")
    return value.astimezone(UTC)


def _coupon(value: str) -> str:
    normalized = value.strip().upper()
    if COUPON_PATTERN.fullmatch(normalized) is None:
        raise ValueError("Coupon code has an invalid format")
    return normalized


class PromotionCreateRequest(StrictPromotionRequest):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    promotion_type: PromotionType
    currency_code: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    percentage_basis_points: int | None = Field(default=None, ge=1, le=10000)
    fixed_amount_minor: MinorAmount | None = None
    buy_quantity: int | None = Field(default=None, ge=1, le=MAX_CART_QUANTITY)
    get_quantity: int | None = Field(default=None, ge=1, le=MAX_CART_QUANTITY)
    starts_at: datetime
    ends_at: datetime | None = None
    priority: int = Field(default=0, ge=-10000, le=10000)
    stackable: bool = False
    eligibility_mode: EligibilityMode = "store_wide"
    reward_scope_mode: RewardScopeMode = "qualifying"
    minimum_qualifying_quantity: int = Field(default=1, ge=1, le=MAX_CART_QUANTITY)
    minimum_subtotal_minor: MinorAmount = 0
    maximum_discounted_units: int | None = Field(default=None, ge=1, le=MAX_CART_QUANTITY)
    maximum_discount_amount_minor: MinorAmount | None = None

    @field_validator("name", "description")
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Text cannot be blank")
        return value

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value)

    @model_validator(mode="after")
    def validate_configuration(self) -> Self:
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("Promotion end must be after its start")
        percentage = self.percentage_basis_points is not None
        fixed = self.fixed_amount_minor is not None and self.fixed_amount_minor > 0
        buy_get = self.buy_quantity is not None and self.get_quantity is not None
        if self.promotion_type == "percentage" and not (
            percentage and self.fixed_amount_minor is None and not buy_get
        ):
            raise ValueError("Percentage promotion configuration is invalid")
        if self.promotion_type == "fixed_amount" and not (
            fixed and self.percentage_basis_points is None and not buy_get
        ):
            raise ValueError("Fixed-amount promotion configuration is invalid")
        if self.promotion_type == "buy_x_get_y" and not (
            buy_get and self.percentage_basis_points is None and self.fixed_amount_minor is None
        ):
            raise ValueError("Buy X Get Y promotion configuration is invalid")
        if self.promotion_type != "buy_x_get_y" and self.reward_scope_mode != "qualifying":
            raise ValueError("Only Buy X Get Y may define an explicit reward scope")
        if self.promotion_type == "buy_x_get_y":
            assert self.buy_quantity is not None and self.get_quantity is not None
            if self.buy_quantity + self.get_quantity > MAX_CART_QUANTITY:
                raise ValueError("Buy X Get Y group is too large")
        if self.maximum_discount_amount_minor == 0:
            raise ValueError("Maximum discount amount must be positive")
        return self


class PromotionUpdateRequest(StrictPromotionRequest):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    priority: int | None = Field(default=None, ge=-10000, le=10000)
    stackable: bool | None = None
    minimum_qualifying_quantity: int | None = Field(default=None, ge=1, le=MAX_CART_QUANTITY)
    minimum_subtotal_minor: MinorAmount | None = None
    maximum_discounted_units: int | None = Field(default=None, ge=1, le=MAX_CART_QUANTITY)
    maximum_discount_amount_minor: MinorAmount | None = None

    @field_validator("starts_at", "ends_at")
    @classmethod
    def require_utc(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value)

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        changed = self.model_fields_set - {"expected_version"}
        if not changed:
            raise ValueError("At least one promotion change is required")
        if "name" in changed:
            if self.name is None or not self.name.strip():
                raise ValueError("Promotion name is required")
            self.name = self.name.strip()
        if "description" in changed and self.description is not None:
            self.description = self.description.strip()
            if not self.description:
                raise ValueError("Description cannot be blank")
        if "starts_at" in changed and self.starts_at is None:
            raise ValueError("Promotion start cannot be null")
        if self.maximum_discount_amount_minor == 0:
            raise ValueError("Maximum discount amount must be positive")
        return self


class PromotionVersionRequest(StrictPromotionRequest):
    expected_version: int = Field(ge=1)


class CouponConfigurationRequest(PromotionVersionRequest):
    coupon_code: str | None = Field(default=None, min_length=3, max_length=64)

    @field_validator("coupon_code")
    @classmethod
    def normalize_coupon(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _coupon(value)


class PromotionScopeInput(StrictPromotionRequest):
    scope_type: ScopeType
    target_id: UUID


class ScopeReplacementRequest(PromotionVersionRequest):
    eligibility_mode: EligibilityMode
    reward_scope_mode: RewardScopeMode = "qualifying"
    qualifying_scopes: list[PromotionScopeInput] = Field(default_factory=list, max_length=500)
    reward_scopes: list[PromotionScopeInput] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_scopes(self) -> Self:
        if self.eligibility_mode == "store_wide" and self.qualifying_scopes:
            raise ValueError("Store-wide eligibility cannot include qualifying scopes")
        if self.eligibility_mode == "scoped" and not self.qualifying_scopes:
            raise ValueError("Scoped eligibility requires at least one qualifying scope")
        if self.reward_scope_mode == "qualifying" and self.reward_scopes:
            raise ValueError("Qualifying reward mode cannot include reward scopes")
        if self.reward_scope_mode == "explicit" and not self.reward_scopes:
            raise ValueError("Explicit reward mode requires at least one reward scope")
        for scopes in (self.qualifying_scopes, self.reward_scopes):
            keys = [(scope.scope_type, scope.target_id) for scope in scopes]
            if len(keys) != len(set(keys)):
                raise ValueError("Promotion scopes must be unique")
        return self


class PromotionScopeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scope_role: ScopeRole
    scope_type: ScopeType
    target_id: UUID
    assigned_at: datetime


class PromotionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: str | None
    promotion_type: PromotionType
    status: PromotionStatus
    currency_code: str
    percentage_basis_points: int | None
    fixed_amount_minor: int | None
    buy_quantity: int | None
    get_quantity: int | None
    starts_at: datetime
    ends_at: datetime | None
    priority: int
    stackable: bool
    eligibility_mode: EligibilityMode
    reward_scope_mode: RewardScopeMode
    coupon_code: str | None
    minimum_qualifying_quantity: int
    minimum_subtotal_minor: int
    maximum_discounted_units: int | None
    maximum_discount_amount_minor: int | None
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class PromotionDetailResponse(PromotionResponse):
    scopes: list[PromotionScopeResponse]


class PromotionPageResponse(BaseModel):
    items: list[PromotionResponse]
    next_cursor: UUID | None


class PreviewLineRequest(StrictPromotionRequest):
    variant_id: UUID
    quantity: int = Field(ge=1, le=MAX_CART_QUANTITY)


class PromotionPreviewRequest(StrictPromotionRequest):
    evaluated_at: datetime
    lines: list[PreviewLineRequest] = Field(min_length=1, max_length=200)
    coupon_codes: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("evaluated_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        return _utc(value)

    @field_validator("coupon_codes")
    @classmethod
    def normalize_coupons(cls, values: list[str]) -> list[str]:
        normalized = [_coupon(value) for value in values]
        if len(normalized) != len(set(normalized)):
            raise ValueError("Coupon codes must be unique")
        return sorted(normalized)

    @model_validator(mode="after")
    def unique_variants(self) -> Self:
        variant_ids = [line.variant_id for line in self.lines]
        if len(variant_ids) != len(set(variant_ids)):
            raise ValueError("Preview variants must be unique")
        return self


class PreviewLineResponse(BaseModel):
    variant_id: UUID
    product_id: UUID
    quantity: int
    unit_price_minor: int
    subtotal_minor: int
    discount_minor: int
    total_minor: int


class PromotionApplicationResponse(BaseModel):
    promotion_id: UUID
    promotion_type: PromotionType
    discount_minor: int
    discounted_units: int


class PromotionPreviewResponse(BaseModel):
    currency_code: str
    evaluated_at: datetime
    subtotal_minor: int
    discount_minor: int
    total_minor: int
    lines: list[PreviewLineResponse]
    applications: list[PromotionApplicationResponse]
