import base64
import binascii
import hashlib
import json
import re
from decimal import Decimal
from uuid import UUID

from app.models.selling_unit import SellingUnit
from app.services.catalog_errors import CatalogValidationError

SKU_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]*$")
CUSTOM_BARCODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._/-]*$")


def combination_key(selections: list[tuple[UUID, UUID]]) -> str:
    return ",".join(f"{option_id}={value_id}" for option_id, value_id in sorted(selections))


def normalize_sku(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().upper()
    if not normalized or len(normalized) > 64 or SKU_PATTERN.fullmatch(normalized) is None:
        raise CatalogValidationError("Invalid SKU")
    return normalized


def validate_barcode(value: str | None, barcode_type: str | None) -> str | None:
    if (value is None) != (barcode_type is None):
        raise CatalogValidationError("Barcode and barcode type must be supplied together")
    if value is None:
        return None
    normalized = value.strip()
    if barcode_type == "gtin":
        if (
            len(normalized) not in (8, 12, 13, 14)
            or not normalized.isascii()
            or not normalized.isdigit()
        ):
            raise CatalogValidationError("Invalid GTIN length or digits")
        checksum = sum(
            int(digit) * (3 if index % 2 == 0 else 1)
            for index, digit in enumerate(reversed(normalized[:-1]))
        )
        if (10 - checksum % 10) % 10 != int(normalized[-1]):
            raise CatalogValidationError("Invalid GTIN check digit")
    elif barcode_type == "custom":
        normalized = normalized.upper()
        if len(normalized) > 64 or CUSTOM_BARCODE_PATTERN.fullmatch(normalized) is None:
            raise CatalogValidationError("Invalid custom barcode")
    else:
        raise CatalogValidationError("Unsupported barcode type")
    return normalized


def validate_quantities(*, unit: SellingUnit, minimum: Decimal, step: Decimal, scale: int) -> None:
    if scale < 0 or scale > 6 or scale > unit.max_quantity_scale:
        raise CatalogValidationError("Quantity scale is unavailable for this selling unit")
    if unit.dimension == "count" and scale != 0:
        raise CatalogValidationError("Count-based selling units require scale zero")
    quantum = Decimal(1).scaleb(-scale)
    for value in (minimum, step):
        if value <= 0 or value != value.quantize(quantum):
            raise CatalogValidationError(
                "Minimum quantity and step must be positive and fit the scale"
            )


def _fingerprint(filters: dict[str, str | bool | None]) -> str:
    canonical = json.dumps(filters, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def encode_variant_cursor(item_id: UUID, filters: dict[str, str | bool | None]) -> str:
    raw = json.dumps({"f": _fingerprint(filters), "id": str(item_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_variant_cursor(cursor: str, filters: dict[str, str | bool | None]) -> UUID:
    try:
        if len(cursor) > 500:
            raise ValueError
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        parsed = json.loads(raw.decode())
        if not isinstance(parsed, dict) or set(parsed) != {"f", "id"}:
            raise ValueError
        if parsed["f"] != _fingerprint(filters):
            raise ValueError
        return UUID(parsed["id"])
    except (
        binascii.Error,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
        TypeError,
        KeyError,
    ) as error:
        raise ValueError("Invalid cursor") from error
