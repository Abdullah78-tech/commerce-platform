"""Inventory schema, exact quantity, authorization, and API boundary checks."""

import runpy
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.api.v1.routes.inventory import _call
from app.main import create_application
from app.models.inventory import (
    InventoryLevel,
    InventoryLocation,
    InventoryMovement,
    InventoryOperation,
)
from app.models.product_variant import ProductVariant
from app.schemas.inventory import (
    AdjustmentRequest,
    LevelCreateRequest,
    LocationCreateRequest,
    TransferRequest,
)
from app.security.permissions import Permission, StoreRole, permissions_for_role
from app.services.inventory import (
    InventoryConflictError,
    InventoryService,
    InventoryValidationError,
)


def test_migration_0013_matches_its_historical_inventory_shape() -> None:
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0013_inventory_foundation.py"
        )
    )
    dialect = postgresql.dialect()
    statements = []
    for model in (InventoryLocation, InventoryLevel, InventoryMovement, InventoryOperation):
        table = model.__table__
        assert isinstance(table, Table)
        table_statement = str(CreateTable(table).compile(dialect=dialect)).strip() + ";"
        if model is InventoryLevel:
            table_statement = table_statement.replace(
                "CONSTRAINT ck_inventory_levels_reserved_nonnegative "
                "CHECK (reserved_quantity >= 0)",
                "CONSTRAINT ck_inventory_levels_reservations_deferred "
                "CHECK (reserved_quantity = 0)",
            ).replace(
                "CHECK (reserved_quantity <= greatest(on_hand_quantity, 0) OR allow_backorder)",
                "CHECK (reserved_quantity <= greatest(on_hand_quantity, 0))",
            )
        statements.append(table_statement)
        statements.extend(
            str(CreateIndex(index).compile(dialect=dialect)).strip() + ";"
            for index in sorted(table.indexes, key=lambda item: str(item.name))
        )
    assert migration["DDL"] == tuple(statements)


def test_exact_micro_units_follow_variant_scale_and_step() -> None:
    variant = ProductVariant(quantity_scale=2, quantity_step=Decimal("0.25"))
    for quantity in (0, 250_000, -250_000, 1_000_000):
        InventoryService._check_quantity(variant, quantity)
    for quantity in (1, 10_000, 100_000, 9_000_000_000_000_000_001):
        with pytest.raises(InventoryValidationError):
            InventoryService._check_quantity(variant, quantity)
    variant.quantity_scale = 0
    variant.quantity_step = Decimal("1")
    with pytest.raises(InventoryValidationError):
        InventoryService._check_quantity(variant, 250_000)


def test_inventory_requests_reject_ownership_and_ambiguous_input() -> None:
    with pytest.raises(ValidationError):
        LocationCreateRequest.model_validate(
            {"code": "MAIN", "name": "Main", "store_id": str(uuid4())}
        )
    with pytest.raises(ValidationError):
        LevelCreateRequest.model_validate(
            {
                "location_id": str(uuid4()),
                "product_id": str(uuid4()),
                "variant_id": str(uuid4()),
                "actor_user_id": str(uuid4()),
            }
        )
    with pytest.raises(ValidationError):
        AdjustmentRequest.model_validate(
            {
                "expected_version": 1,
                "quantity_delta": 1_000_000,
                "reason_code": "transfer_in",
                "idempotency_key": "retry-key-1234567",
            }
        )
    with pytest.raises(ValidationError):
        TransferRequest.model_validate(
            {
                "source_level_id": str(uuid4()),
                "destination_level_id": str(uuid4()),
                "expected_source_version": 1,
                "expected_destination_version": 1,
                "quantity": 1_000_000,
                "idempotency_key": "too-short",
            }
        )
    level_id = uuid4()
    with pytest.raises(ValidationError):
        TransferRequest(
            source_level_id=level_id,
            destination_level_id=level_id,
            expected_source_version=1,
            expected_destination_version=1,
            quantity=1_000_000,
            idempotency_key="same-location-key",
        )
    with pytest.raises(ValidationError):
        AdjustmentRequest(
            expected_version=1,
            quantity_delta=1_000_000,
            reason_code="manual_increase",
            external_reference="C:/private/file",
            idempotency_key="unsafe-reference-key",
        )


def test_inventory_permission_matrix_is_explicit() -> None:
    for role in StoreRole:
        permissions = permissions_for_role(role)
        assert Permission.INVENTORY_READ in permissions
        assert (Permission.INVENTORY_MANAGE in permissions) == (
            role in {StoreRole.STORE_OWNER, StoreRole.STORE_ADMIN, StoreRole.INVENTORY_MANAGER}
        )


def test_inventory_routes_require_authentication() -> None:
    client = TestClient(create_application())
    prefix = f"/api/v1/admin/stores/{uuid4()}/inventory"
    assert client.get(f"{prefix}/locations").status_code == 401
    assert (
        client.post(f"{prefix}/locations", json={"code": "MAIN", "name": "Main"}).status_code == 401
    )
    assert client.get(f"{prefix}/movements").status_code == 401


async def test_stale_version_maps_to_structured_http_conflict() -> None:
    async def stale() -> None:
        raise InventoryConflictError("stale_version")

    with pytest.raises(HTTPException) as error:
        await _call(stale)
    assert error.value.status_code == 409
    assert error.value.detail == {"code": "stale_version"}
