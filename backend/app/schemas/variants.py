from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Code = Annotated[
    str,
    StringConstraints(min_length=1, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"),
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
SKU = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9._/-]*$")
]
Barcode = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=6)]


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductVersionRequest(StrictRequest):
    expected_product_version: int = Field(ge=1)


class ChildVersionRequest(ProductVersionRequest):
    expected_version: int = Field(ge=1)


class OptionCreateRequest(ProductVersionRequest):
    code: Code
    display_name: DisplayName
    sort_position: int = Field(default=0, ge=0)


class OptionUpdateRequest(ChildVersionRequest):
    display_name: DisplayName | None = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if "display_name" not in self.model_fields_set:
            raise ValueError("At least one option field is required")
        if self.display_name is None:
            raise ValueError("Option fields cannot be null")
        return self


class ChildReorderRequest(ChildVersionRequest):
    sort_position: int = Field(ge=0)


class ChildArchiveRequest(ChildVersionRequest):
    pass


class OptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    code: str
    display_name: str
    sort_position: int
    status: Literal["active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class OptionValueCreateRequest(ProductVersionRequest):
    expected_option_version: int = Field(ge=1)
    code: Code
    display_name: DisplayName
    sort_position: int = Field(default=0, ge=0)


class OptionValueChangeRequest(ChildVersionRequest):
    expected_option_version: int = Field(ge=1)
    display_name: DisplayName | None = None
    sort_position: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_change(self) -> Self:
        fields = self.model_fields_set & {"display_name", "sort_position"}
        if not fields:
            raise ValueError("At least one value field is required")
        if any(getattr(self, field) is None for field in fields):
            raise ValueError("Value fields cannot be null")
        return self


class OptionValueReorderRequest(ChildReorderRequest):
    expected_option_version: int = Field(ge=1)


class OptionValueArchiveRequest(ChildArchiveRequest):
    expected_option_version: int = Field(ge=1)


class OptionValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    option_id: UUID
    code: str
    display_name: str
    sort_position: int
    status: Literal["active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class VariantSelectionInput(StrictRequest):
    option_id: UUID
    value_id: UUID


class VariantAttributes(StrictRequest):
    sku: str | None = Field(default=None, max_length=64)
    barcode: Barcode | None = None
    barcode_type: Literal["gtin", "custom"] | None = None
    selling_unit_code: str = Field(default="item", min_length=1, max_length=32)
    minimum_quantity: Quantity = Decimal("1")
    quantity_step: Quantity = Decimal("1")
    quantity_scale: int = Field(default=0, ge=0, le=6)

    @model_validator(mode="after")
    def validate_barcode_pair(self) -> Self:
        if (self.barcode is None) != (self.barcode_type is None):
            raise ValueError("Barcode and barcode type must be supplied together")
        return self


class VariantCreateRequest(VariantAttributes, ProductVersionRequest):
    selections: list[VariantSelectionInput] = Field(default_factory=list, max_length=5)


class VariantUpdateRequest(ProductVersionRequest):
    expected_variant_version: int = Field(ge=1)
    sku: str | None = Field(default=None, max_length=64)
    barcode: Barcode | None = None
    barcode_type: Literal["gtin", "custom"] | None = None
    selling_unit_code: str | None = Field(default=None, min_length=1, max_length=32)
    minimum_quantity: Quantity | None = None
    quantity_step: Quantity | None = None
    quantity_scale: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def require_change(self) -> Self:
        fields = self.model_fields_set - {"expected_product_version", "expected_variant_version"}
        if not fields:
            raise ValueError("At least one variant field is required")
        if ("barcode" in fields) != ("barcode_type" in fields):
            raise ValueError("Barcode and barcode type must be updated together")
        if any(
            getattr(self, field) is None for field in fields - {"sku", "barcode", "barcode_type"}
        ):
            raise ValueError("Variant fields cannot be null")
        return self


class VariantArchiveRequest(ProductVersionRequest):
    expected_variant_version: int = Field(ge=1)


class VariantResponse(BaseModel):
    id: UUID
    product_id: UUID
    sku: str | None
    barcode: str | None
    barcode_type: str | None
    status: str
    version: int
    selling_unit_code: str
    minimum_quantity: Decimal
    quantity_step: Decimal
    quantity_scale: int
    selections: list[VariantSelectionInput]
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class VariantPageResponse(BaseModel):
    items: list[VariantResponse]
    next_cursor: str | None


class OptionValuesChoice(StrictRequest):
    option_id: UUID
    value_ids: list[UUID] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_values(self) -> Self:
        if len(self.value_ids) != len(set(self.value_ids)):
            raise ValueError("Value IDs must be unique within an option")
        return self


class CombinationRequest(StrictRequest):
    choices: list[OptionValuesChoice] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def unique_options(self) -> Self:
        option_ids = [choice.option_id for choice in self.choices]
        if len(option_ids) != len(set(option_ids)):
            raise ValueError("Option IDs must be unique")
        return self


class GenerateVariantsRequest(CombinationRequest, ProductVersionRequest):
    pass


class CombinationResult(BaseModel):
    selections: list[VariantSelectionInput]
    status: Literal["created", "already_existing", "archived_conflict", "invalid", "missing"]
    variant_id: UUID | None = None
    reason_code: str | None = None


class CombinationPageResponse(BaseModel):
    items: list[CombinationResult]
    product_version: int


class SellingUnitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    dimension: Literal["count", "length"]
    max_quantity_scale: int
    label_key: str
