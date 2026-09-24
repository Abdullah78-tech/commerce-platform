"""Strict administrator inventory requests and bounded response projections."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_QUANTITY = 9_000_000_000_000_000_000
ReasonCode = Literal[
    "opening_stock",
    "manual_increase",
    "manual_decrease",
    "stock_count_correction",
    "damaged",
    "returned",
    "transfer_in",
    "transfer_out",
]
AvailabilityState = Literal["in_stock", "low_stock", "out_of_stock", "backorder"]


class InventoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LocationCreateRequest(InventoryRequest):
    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z0-9][A-Z0-9_-]*$")
    name: str = Field(min_length=1, max_length=120)
    fulfillment_priority: int = Field(default=0, ge=0, le=10000)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Location name is required")
        return value


class LocationUpdateRequest(InventoryRequest):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    fulfillment_priority: int | None = Field(default=None, ge=0, le=10000)

    @model_validator(mode="after")
    def require_update(self) -> Self:
        fields = self.model_fields_set & {"name", "fulfillment_priority"}
        if not fields or any(getattr(self, field) is None for field in fields):
            raise ValueError("A non-null location change is required")
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("Location name is required")
        return self


class VersionRequest(InventoryRequest):
    expected_version: int = Field(ge=1)


class LocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    status: Literal["active", "archived"]
    fulfillment_priority: int
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class LocationPageResponse(BaseModel):
    items: list[LocationResponse]
    next_cursor: UUID | None


class LevelCreateRequest(InventoryRequest):
    location_id: UUID
    product_id: UUID
    variant_id: UUID
    safety_stock_quantity: int = Field(default=0, ge=0, le=MAX_QUANTITY)
    low_stock_threshold: int = Field(default=0, ge=0, le=MAX_QUANTITY)
    allow_backorder: bool = False


class LevelUpdateRequest(InventoryRequest):
    expected_version: int = Field(ge=1)
    safety_stock_quantity: int | None = Field(default=None, ge=0, le=MAX_QUANTITY)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=MAX_QUANTITY)
    allow_backorder: bool | None = None

    @model_validator(mode="after")
    def require_update(self) -> Self:
        fields = self.model_fields_set & {
            "safety_stock_quantity",
            "low_stock_threshold",
            "allow_backorder",
        }
        if not fields or any(getattr(self, field) is None for field in fields):
            raise ValueError("A non-null inventory policy change is required")
        return self


class LevelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    location_id: UUID
    product_id: UUID
    variant_id: UUID
    on_hand_quantity: int
    reserved_quantity: int
    safety_stock_quantity: int
    low_stock_threshold: int
    allow_backorder: bool
    version: int
    created_at: datetime
    updated_at: datetime
    available_quantity: int
    availability_state: AvailabilityState


class LevelPageResponse(BaseModel):
    items: list[LevelResponse]
    next_cursor: UUID | None


class VariantAvailabilityResponse(BaseModel):
    product_id: UUID
    variant_id: UUID
    available_quantity: int
    availability_state: AvailabilityState
    active_location_count: int


class AdjustmentRequest(InventoryRequest):
    expected_version: int = Field(ge=1)
    quantity_delta: int = Field(ge=-MAX_QUANTITY, le=MAX_QUANTITY)
    reason_code: ReasonCode
    external_reference: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def validate_reason(self) -> Self:
        if self.reason_code in {"transfer_in", "transfer_out"}:
            raise ValueError("Use the transfer endpoint for transfer reasons")
        if (
            self.reason_code in {"manual_increase", "returned", "opening_stock"}
            and self.quantity_delta < 0
        ):
            raise ValueError("Reason requires a nonnegative adjustment")
        if self.reason_code in {"manual_decrease", "damaged"} and self.quantity_delta > 0:
            raise ValueError("Reason requires a nonpositive adjustment")
        if self.external_reference is not None:
            self.external_reference = self.external_reference.strip()
            if not self.external_reference:
                raise ValueError("Reference cannot be empty")
        return self


class AdjustmentResponse(BaseModel):
    level: LevelResponse
    movement_id: UUID | None


class TransferRequest(InventoryRequest):
    source_level_id: UUID
    destination_level_id: UUID
    expected_source_version: int = Field(ge=1)
    expected_destination_version: int = Field(ge=1)
    quantity: int = Field(gt=0, le=MAX_QUANTITY)
    external_reference: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def validate_transfer(self) -> Self:
        if self.source_level_id == self.destination_level_id:
            raise ValueError("Transfer locations must differ")
        if self.external_reference is not None:
            self.external_reference = self.external_reference.strip()
            if not self.external_reference:
                raise ValueError("Reference cannot be empty")
        return self


class TransferResponse(BaseModel):
    source: LevelResponse
    destination: LevelResponse
    transfer_out_movement_id: UUID
    transfer_in_movement_id: UUID


class MovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    location_id: UUID
    product_id: UUID
    variant_id: UUID
    inventory_level_id: UUID
    movement_type: Literal["adjustment", "transfer_out", "transfer_in"]
    quantity_delta: int
    resulting_on_hand_quantity: int
    resulting_level_version: int
    reason_code: ReasonCode
    external_reference: str | None
    actor_user_id: UUID
    created_at: datetime


class MovementPageResponse(BaseModel):
    items: list[MovementResponse]
    next_cursor: UUID | None
