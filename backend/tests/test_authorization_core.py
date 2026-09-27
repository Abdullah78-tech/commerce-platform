from dataclasses import FrozenInstanceError
from typing import Annotated
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.security.context import StoreAccessContext
from app.security.permissions import ROLE_PERMISSIONS, Permission, StoreRole
from app.security.principal import VerifiedPrincipal, require_verified_principal


def test_permission_matrix_is_explicit_and_least_privilege() -> None:
    assert set(ROLE_PERMISSIONS) == set(StoreRole)
    assert Permission.OWNERSHIP_TRANSFER in ROLE_PERMISSIONS[StoreRole.STORE_OWNER]
    assert Permission.STORE_SETTINGS_MANAGE in ROLE_PERMISSIONS[StoreRole.STORE_OWNER]
    assert Permission.MEMBERSHIP_MANAGE in ROLE_PERMISSIONS[StoreRole.STORE_ADMIN]
    assert Permission.STORE_SETTINGS_MANAGE in ROLE_PERMISSIONS[StoreRole.STORE_ADMIN]
    assert Permission.OWNERSHIP_TRANSFER not in ROLE_PERMISSIONS[StoreRole.STORE_ADMIN]
    assert Permission.PRODUCT_MANAGE in ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]
    assert Permission.ORDER_MANAGE not in ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]
    assert Permission.ORDER_MANAGE in ROLE_PERMISSIONS[StoreRole.ORDER_MANAGER]
    assert Permission.INVENTORY_MANAGE in ROLE_PERMISSIONS[StoreRole.INVENTORY_MANAGER]
    assert Permission.STORE_SETTINGS_MANAGE not in ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]
    assert Permission.STORE_SETTINGS_MANAGE not in ROLE_PERMISSIONS[StoreRole.INVENTORY_MANAGER]
    assert ROLE_PERMISSIONS[StoreRole.VIEWER] == {
        Permission.STORE_READ,
        Permission.DOMAIN_READ,
        Permission.PRODUCT_READ,
        Permission.ORDER_READ,
        Permission.INVENTORY_READ,
        Permission.STORE_SETTINGS_READ,
        Permission.PROMOTIONS_READ,
    }


def test_store_access_context_is_immutable() -> None:
    context = StoreAccessContext(
        store_id=uuid4(),
        principal_user_id=uuid4(),
        role=StoreRole.VIEWER,
        permissions=ROLE_PERMISSIONS[StoreRole.VIEWER],
        authorization_scope="store",
    )
    with pytest.raises(FrozenInstanceError):
        context.__setattr__("role", StoreRole.STORE_OWNER)


def test_production_principal_boundary_fails_closed_and_allows_explicit_test_override() -> None:
    application = FastAPI()

    @application.get("/boundary-test")
    async def boundary_test(
        principal: Annotated[VerifiedPrincipal, Depends(require_verified_principal)],
    ) -> dict[str, str]:
        return {"user_id": str(principal.user_id)}

    client = TestClient(application)
    assert client.get("/boundary-test", headers={"X-User-ID": str(uuid4())}).status_code == 401

    test_principal = VerifiedPrincipal(user_id=uuid4())
    application.dependency_overrides[require_verified_principal] = lambda: test_principal
    response = client.get(
        "/boundary-test",
        headers={
            "X-User-ID": str(uuid4()),
            "X-Store-ID": str(uuid4()),
            "X-Role": "store_owner",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"user_id": str(test_principal.user_id)}
