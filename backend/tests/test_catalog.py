from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.routes.catalog import require_product_read, router
from app.database.session import get_database_session
from app.schemas.catalog import (
    AssignmentInput,
    CategoryCreateRequest,
    CategoryUpdateRequest,
    CollectionCreateRequest,
    CollectionUpdateRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
    ReplaceAssignmentsRequest,
)
from app.security.permissions import ROLE_PERMISSIONS, Permission, StoreRole
from app.services.catalog_pagination import (
    decode_id_cursor,
    decode_sort_cursor,
    encode_id_cursor,
    encode_sort_cursor,
)


def test_catalog_permissions_follow_committed_matrix() -> None:
    assert Permission.PRODUCT_MANAGE in ROLE_PERMISSIONS[StoreRole.STORE_OWNER]
    assert Permission.PRODUCT_MANAGE in ROLE_PERMISSIONS[StoreRole.STORE_ADMIN]
    assert Permission.PRODUCT_MANAGE in ROLE_PERMISSIONS[StoreRole.PRODUCT_MANAGER]
    assert Permission.PRODUCT_MANAGE not in ROLE_PERMISSIONS[StoreRole.INVENTORY_MANAGER]
    assert Permission.PRODUCT_MANAGE not in ROLE_PERMISSIONS[StoreRole.VIEWER]
    assert Permission.PRODUCT_READ in ROLE_PERMISSIONS[StoreRole.INVENTORY_MANAGER]
    assert Permission.PRODUCT_READ in ROLE_PERMISSIONS[StoreRole.VIEWER]


def test_product_input_cannot_supply_store_or_currency() -> None:
    for forbidden in ({"store_id": str(uuid4())}, {"currency": "USD"}):
        with pytest.raises(ValidationError):
            ProductCreateRequest(name="Product", slug="product", **forbidden)  # type: ignore[arg-type]


def test_assignment_input_rejects_duplicate_targets() -> None:
    target_id = uuid4()
    with pytest.raises(ValidationError, match="must be unique"):
        ReplaceAssignmentsRequest(
            expected_version=1,
            assignments=[
                AssignmentInput(target_id=target_id),
                AssignmentInput(target_id=target_id),
            ],
        )


def test_catalog_cursors_round_trip_and_reject_invalid_values() -> None:
    item_id = uuid4()
    assert decode_sort_cursor(encode_sort_cursor(42, item_id)) == (42, item_id)
    assert decode_id_cursor(encode_id_cursor(item_id)) == item_id
    with pytest.raises(ValueError, match="Invalid cursor"):
        decode_sort_cursor("invalid")
    with pytest.raises(ValueError, match="Invalid cursor"):
        decode_id_cursor("invalid")


@pytest.mark.parametrize(
    ("request_type", "extra"),
    [
        (CategoryCreateRequest, {}),
        (CollectionCreateRequest, {}),
        (ProductCreateRequest, {}),
        (CategoryUpdateRequest, {"expected_version": 1}),
        (CollectionUpdateRequest, {"expected_version": 1}),
        (ProductUpdateRequest, {"expected_version": 1}),
    ],
)
def test_catalog_name_and_slug_limits_are_validated_before_database_access(
    request_type: type, extra: dict[str, int]
) -> None:
    valid = request_type(name="n" * 250, slug="s" * 160, **extra)
    assert len(valid.name) == 250
    assert len(valid.slug) == 160
    with pytest.raises(ValidationError, match="250 characters"):
        request_type(name="n" * 251, slug="slug", **extra)
    with pytest.raises(ValidationError, match="160 characters"):
        request_type(name="Name", slug="s" * 161, **extra)


@pytest.mark.parametrize("resource", ["categories", "collections", "products"])
@pytest.mark.parametrize("cursor", ["a", "invalid", "_w"])
def test_malformed_catalog_cursor_returns_http_400(resource: str, cursor: str) -> None:
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[require_product_read] = lambda: None
    application.dependency_overrides[get_database_session] = lambda: None
    with TestClient(application) as client:
        response = client.get(f"/admin/stores/{uuid4()}/{resource}", params={"cursor": cursor})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid cursor"}


def test_all_phase_3c_admin_routes_are_registered() -> None:
    routes = {
        (route.path, tuple(sorted(route.methods or set())))
        for route in router.routes
        if isinstance(route, APIRoute)
    }
    expected = {
        ("/admin/stores/{store_id}/categories", ("GET",)),
        ("/admin/stores/{store_id}/categories", ("POST",)),
        ("/admin/stores/{store_id}/categories/{category_id}", ("GET",)),
        ("/admin/stores/{store_id}/categories/{category_id}", ("PATCH",)),
        ("/admin/stores/{store_id}/categories/{category_id}/move", ("POST",)),
        ("/admin/stores/{store_id}/categories/{category_id}/reorder", ("POST",)),
        ("/admin/stores/{store_id}/categories/{category_id}/archive", ("POST",)),
        ("/admin/stores/{store_id}/collections", ("GET",)),
        ("/admin/stores/{store_id}/collections", ("POST",)),
        ("/admin/stores/{store_id}/collections/{collection_id}", ("GET",)),
        ("/admin/stores/{store_id}/collections/{collection_id}", ("PATCH",)),
        ("/admin/stores/{store_id}/collections/{collection_id}/reorder", ("POST",)),
        ("/admin/stores/{store_id}/collections/{collection_id}/archive", ("POST",)),
        ("/admin/stores/{store_id}/products", ("GET",)),
        ("/admin/stores/{store_id}/products", ("POST",)),
        ("/admin/stores/{store_id}/products/{product_id}", ("GET",)),
        ("/admin/stores/{store_id}/products/{product_id}", ("PATCH",)),
        ("/admin/stores/{store_id}/products/{product_id}/archive", ("POST",)),
        ("/admin/stores/{store_id}/products/{product_id}/categories", ("PUT",)),
        ("/admin/stores/{store_id}/products/{product_id}/collections", ("PUT",)),
    }
    assert expected <= routes
