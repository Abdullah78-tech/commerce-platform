from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AttributeType = Literal[
    "short_text",
    "long_text",
    "integer",
    "decimal",
    "boolean",
    "date",
    "single_choice",
    "multiple_choice",
]


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AttributeCreateRequest(StrictRequest):
    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    help_text: str | None = Field(default=None, max_length=1000)
    data_type: AttributeType
    unit_code: str | None = Field(default=None, max_length=32)


class AttributeUpdateRequest(StrictRequest):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    help_text: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        if not self.model_fields_set - {"expected_version"} or (
            "name" in self.model_fields_set and self.name is None
        ):
            raise ValueError("A non-null metadata change is required")
        return self


class VersionRequest(StrictRequest):
    expected_version: int = Field(ge=1)


class AttributeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    store_id: UUID
    code: str
    name: str
    help_text: str | None
    data_type: AttributeType
    unit_code: str | None
    status: Literal["active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class AttributePageResponse(BaseModel):
    items: list[AttributeResponse]
    next_cursor: UUID | None


class ChoiceCreateRequest(StrictRequest):
    code: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=160)
    sort_position: int = Field(default=0, ge=0, le=9_223_372_036_854_775_807)


class ChoiceUpdateRequest(VersionRequest):
    label: str | None = Field(default=None, min_length=1, max_length=160)
    sort_position: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807)

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        if not self.model_fields_set - {"expected_version"}:
            raise ValueError("A choice change is required")
        for field in self.model_fields_set - {"expected_version"}:
            if getattr(self, field) is None:
                raise ValueError("Choice fields cannot be null")
        return self


class ChoiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    store_id: UUID
    attribute_definition_id: UUID
    code: str
    label: str
    sort_position: int
    status: Literal["active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class ChoicePageResponse(BaseModel):
    items: list[ChoiceResponse]
    next_cursor: str | None


class TemplateAssignmentInput(StrictRequest):
    attribute_definition_id: UUID
    required: bool = False
    filterable: bool = False
    searchable: bool = False
    comparable: bool = False
    display_group: str = Field(default="General", min_length=1, max_length=80)
    sort_position: int = Field(default=0, ge=0, le=9_223_372_036_854_775_807)


class ReplaceTemplateRequest(VersionRequest):
    assignments: list[TemplateAssignmentInput] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_attributes(self) -> Self:
        ids = [item.attribute_definition_id for item in self.assignments]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate attribute IDs")
        return self


class TemplateAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    attribute_definition_id: UUID
    required: bool
    filterable: bool
    searchable: bool
    comparable: bool
    display_group: str
    sort_position: int


class CategoryTemplateResponse(BaseModel):
    category_id: UUID
    category_version: int
    assignments: list[TemplateAssignmentResponse]


class ProductAttributeInput(StrictRequest):
    attribute_definition_id: UUID
    short_text_value: str | None = Field(default=None, min_length=1, max_length=500)
    long_text_value: str | None = Field(default=None, min_length=1, max_length=10000)
    integer_value: int | None = Field(
        default=None, ge=-9_223_372_036_854_775_808, le=9_223_372_036_854_775_807
    )
    decimal_value: Decimal | None = Field(default=None, max_digits=18, decimal_places=6)
    boolean_value: bool | None = None
    date_value: date | None = None
    choice_id: UUID | None = None
    choice_ids: list[UUID] | None = Field(default=None, max_length=100)

    @field_validator("decimal_value", mode="before")
    @classmethod
    def reject_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("Decimal values must not be floating point")
        return value

    @model_validator(mode="after")
    def one_value(self) -> Self:
        fields = (
            "short_text_value",
            "long_text_value",
            "integer_value",
            "decimal_value",
            "boolean_value",
            "date_value",
            "choice_id",
            "choice_ids",
        )
        if sum(getattr(self, field) is not None for field in fields) != 1:
            raise ValueError("Exactly one typed value is required")
        if self.choice_ids is not None:
            if not self.choice_ids or len(self.choice_ids) != len(set(self.choice_ids)):
                raise ValueError("Choice IDs must be nonempty and unique")
        return self


class ReplaceProductAttributesRequest(VersionRequest):
    values: list[ProductAttributeInput] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_attributes(self) -> Self:
        ids = [item.attribute_definition_id for item in self.values]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate attribute IDs")
        choice_ids = [
            choice_id
            for item in self.values
            for choice_id in (
                [item.choice_id] if item.choice_id is not None else item.choice_ids or []
            )
        ]
        if len(choice_ids) != len(set(choice_ids)):
            raise ValueError("Duplicate choice IDs")
        if sum(len(item.choice_ids or []) or 1 for item in self.values) > 100:
            raise ValueError("At most 100 values or selections are allowed")
        return self


class ProductAttributeValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    attribute_definition_id: UUID
    value_type: AttributeType
    short_text_value: str | None
    long_text_value: str | None
    integer_value: int | None
    decimal_value: Decimal | None
    boolean_value: bool | None
    date_value: date | None
    choice_id: UUID | None
    sort_position: int


class ProductAttributesResponse(BaseModel):
    product_id: UUID
    product_version: int
    values: list[ProductAttributeValueResponse]


class ResolvedAttributeResponse(BaseModel):
    attribute: AttributeResponse
    required: bool
    filterable: bool
    searchable: bool
    comparable: bool
    display_group: str
    sort_position: int


class DescriptionUpdateRequest(VersionRequest):
    document: dict[str, Any]


class DescriptionResponse(BaseModel):
    product_id: UUID
    product_version: int
    schema_version: int
    document: dict[str, Any]
    plain_text: str
