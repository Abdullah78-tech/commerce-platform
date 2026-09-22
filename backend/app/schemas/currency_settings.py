from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints

CurrencyCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=False,
        to_upper=False,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Z]{3}$",
    ),
]
CurrencyClassification = Literal[
    "currency",
    "fund",
    "accounting_unit",
    "precious_metal",
    "testing",
    "no_currency",
    "other",
]


class CurrencyResponse(BaseModel):
    code: str
    numeric_code: str
    name: str
    minor_unit_count: int | None
    classification: CurrencyClassification
    is_storefront_selectable: bool


class CurrencySearchResponse(BaseModel):
    items: list[CurrencyResponse]


class InitializeStoreCurrencyRequest(BaseModel):
    currency_code: CurrencyCode


class StoreCurrencySettingsResponse(BaseModel):
    store_id: UUID
    default_currency: CurrencyResponse
    default_price_list_id: UUID
    configured_at: datetime
