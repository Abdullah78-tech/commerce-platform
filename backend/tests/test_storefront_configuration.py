"""Storefront presentation contracts, permissions, references, and route boundaries."""

import runpy
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1.routes.storefront_admin import _call
from app.main import create_application
from app.schemas.storefront_admin import (
    BrandingConfiguration,
    HomepageConfiguration,
    NavigationConfiguration,
    StorefrontDraftDocument,
    StorefrontEditorContextResponse,
    StorefrontLink,
    ThemeConfiguration,
    validate_https_url,
)
from app.security.permissions import Permission, StoreRole, permissions_for_role
from app.services.admin_pagination import (
    InvalidAdminCursorError,
    decode_admin_cursor,
    encode_admin_cursor,
)
from app.services.storefront_configuration import (
    StorefrontConfigurationConflictError,
    default_document,
    document_references,
)


def valid_theme() -> dict[str, object]:
    return {
        "preset": "electronics",
        "palette": {
            "background": "#FFFFFF",
            "surface": "#F3F4F6",
            "text": "#111827",
            "muted_text": "#4B5563",
            "primary": "#1D4ED8",
            "primary_text": "#FFFFFF",
            "border": "#D1D5DB",
        },
        "typography": "modern",
        "button_style": "solid",
        "corner_radius": "subtle",
        "spacing_density": "comfortable",
        "product_card_style": "bordered",
        "header_style": "minimal",
        "footer_style": "columns",
    }


def test_migration_0017_is_the_only_new_revision_and_follows_0016() -> None:
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0017_storefront_presentation_configuration.py"
        )
    )
    assert migration["revision"] == "0017"
    assert migration["down_revision"] == "0016"


def test_administrator_cursors_are_deterministic_and_scope_bound() -> None:
    identifier = uuid4()
    cursor = encode_admin_cursor(
        scope="store:one:category", search="chairs", order="Chair", identifier=identifier
    )
    assert cursor == encode_admin_cursor(
        scope="store:one:category", search="chairs", order="Chair", identifier=identifier
    )
    assert decode_admin_cursor(cursor, scope="store:one:category", search="chairs") == (
        "Chair",
        identifier,
    )
    for scope, search in (("store:two:category", "chairs"), ("store:one:category", "tables")):
        with pytest.raises(InvalidAdminCursorError):
            decode_admin_cursor(cursor, scope=scope, search=search)


def test_theme_tokens_are_strict_and_require_accessible_contrast() -> None:
    theme = ThemeConfiguration.model_validate(valid_theme())
    assert theme.palette.primary == "#1D4ED8"
    invalid = valid_theme()
    invalid["palette"] = {**invalid["palette"], "text": "#FFFFFF"}  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="contrast"):
        ThemeConfiguration.model_validate(invalid)
    invalid_color = valid_theme()
    invalid_color["palette"] = {  # type: ignore[assignment]
        **invalid_color["palette"],  # type: ignore[dict-item]
        "primary": "rgb(0, 0, 0)",
    }
    with pytest.raises(ValidationError, match="hexadecimal"):
        ThemeConfiguration.model_validate(invalid_color)
    with pytest.raises(ValidationError):
        ThemeConfiguration.model_validate({**valid_theme(), "custom_css": "body{}"})


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,bad",
        "file:///secret",
        "//example.com/path",
        "https://user:secret@example.com",
        "https://example.com/bad path",
        r"https://example.com\@evil.example",
        r"https://example.com\path",
        "https://example.com/%0Apath",
        "https://example.com/%5cpath",
        "https://example.com/\x01path",
        "https://[::1",
        "https://example.com:99999/path",
        "http://example.com",
    ],
)
def test_external_navigation_urls_fail_closed(url: str) -> None:
    with pytest.raises(ValueError):
        validate_https_url(url)
    with pytest.raises(ValidationError):
        StorefrontLink(kind="external", url=url)


def test_navigation_is_bounded_deterministic_and_rejects_unknown_fields() -> None:
    safe = NavigationConfiguration.model_validate(
        {
            "header": [
                {
                    "key": "shop",
                    "label": "Shop",
                    "link": {"kind": "internal", "destination": "products"},
                    "children": [
                        {
                            "key": "search",
                            "label": "Search",
                            "link": {"kind": "internal", "destination": "search"},
                        }
                    ],
                }
            ],
            "footer": [],
        }
    )
    assert [item.key for item in safe.header] == ["shop"]
    assert safe.header[0].enabled is True
    safe.header[0].enabled = False
    assert safe.model_dump(mode="json")["header"][0]["enabled"] is False  # type: ignore[index]
    nested = safe.model_dump()
    nested["header"][0]["children"][0]["children"] = [  # type: ignore[index]
        {
            "key": "too-deep",
            "label": "Too deep",
            "link": {"kind": "internal", "destination": "home"},
        }
    ]
    with pytest.raises(ValidationError, match="nesting"):
        NavigationConfiguration.model_validate(nested)
    with pytest.raises(ValidationError):
        StorefrontLink.model_validate(
            {"kind": "internal", "destination": "policy", "policy_slug": "privacy"}
        )


def test_configured_media_requires_explicit_bounded_accessibility_text() -> None:
    asset_id = uuid4()
    informative = HomepageConfiguration.model_validate(
        {
            "sections": [
                {
                    "type": "hero",
                    "key": "hero",
                    "title": "Welcome",
                    "media_asset_id": asset_id,
                    "media_alt_text": "  A composed storefront display  ",
                },
                {
                    "type": "image_with_text",
                    "key": "story",
                    "title": "Our story",
                    "body": "Made carefully.",
                    "media_asset_id": asset_id,
                    "media_alt_text": "  An artisan at work  ",
                },
            ]
        }
    )
    assert informative.sections[0].media_alt_text == "A composed storefront display"  # type: ignore[union-attr]
    assert informative.sections[1].media_alt_text == "An artisan at work"  # type: ignore[union-attr]
    decorative = HomepageConfiguration.model_validate(
        {
            "sections": [
                {
                    "type": "hero",
                    "key": "decorative",
                    "title": "Welcome",
                    "media_asset_id": asset_id,
                    "decorative": True,
                }
            ]
        }
    )
    assert decorative.sections[0].decorative is True  # type: ignore[union-attr]
    for section in (
        {
            "type": "hero",
            "key": "missing-alt",
            "title": "Welcome",
            "media_asset_id": asset_id,
        },
        {
            "type": "hero",
            "key": "ambiguous",
            "title": "Welcome",
            "media_asset_id": asset_id,
            "media_alt_text": "Informative",
            "decorative": True,
        },
        {
            "type": "image_with_text",
            "key": "blank-alt",
            "title": "Story",
            "body": "Body",
            "media_asset_id": asset_id,
            "media_alt_text": "   ",
        },
    ):
        with pytest.raises(ValidationError):
            HomepageConfiguration.model_validate({"sections": [section]})


def test_homepage_sections_reject_executable_or_excessive_configuration() -> None:
    with pytest.raises(ValidationError):
        HomepageConfiguration.model_validate(
            {
                "sections": [
                    {
                        "type": "script",
                        "key": "bad",
                        "enabled": True,
                        "javascript": "alert(1)",
                    }
                ]
            }
        )
    with pytest.raises(ValidationError):
        HomepageConfiguration.model_validate(
            {
                "sections": [
                    {
                        "type": "newsletter",
                        "key": f"section-{index}",
                        "title": "Updates",
                    }
                    for index in range(31)
                ]
            }
        )


def test_branding_rejects_internal_fields_and_normalizes_safe_contacts() -> None:
    branding = BrandingConfiguration(
        display_name=" Example ",
        support_email=" SUPPORT@EXAMPLE.COM ",
        support_phone="+12065550100",
    )
    assert branding.display_name == "Example"
    assert branding.support_email == "support@example.com"
    with pytest.raises(ValidationError):
        BrandingConfiguration.model_validate(
            {
                "display_name": "Unsafe",
                "store_id": str(uuid4()),
                "logo_url": "https://example.com/logo.png",
            }
        )


def test_reference_extraction_is_store_neutral_and_deterministic() -> None:
    asset_id = uuid4()
    product_id = uuid4()
    document = StorefrontDraftDocument(
        branding=BrandingConfiguration(display_name="Store", logo_asset_id=asset_id),
        theme=ThemeConfiguration.model_validate(valid_theme()),
        navigation=NavigationConfiguration(),
        homepage=HomepageConfiguration.model_validate(
            {
                "sections": [
                    {
                        "type": "featured_products",
                        "key": "featured",
                        "title": "Featured",
                        "product_ids": [product_id],
                    }
                ]
            }
        ),
    )
    assert [
        (item.path, item.target_type, item.target_id) for item in document_references(document)
    ] == [
        ("branding.logo_asset_id", "media", asset_id),
        ("homepage.0.product_ids.0", "product", product_id),
    ]


def test_permission_matrix_limits_storefront_writes_to_store_leadership() -> None:
    for role in StoreRole:
        assert Permission.PRODUCT_READ in permissions_for_role(role)
        assert (Permission.STOREFRONT_MANAGE in permissions_for_role(role)) == (
            role in {StoreRole.STORE_OWNER, StoreRole.STORE_ADMIN}
        )


def test_admin_routes_require_authentication_and_public_routes_have_no_mutations() -> None:
    client = TestClient(create_application())
    prefix = f"/api/v1/admin/stores/{uuid4()}/storefront"
    assert client.get(f"{prefix}/branding/draft").status_code == 401
    assert client.get(f"{prefix}/editor-context").status_code == 401
    assert client.get("/api/v1/admin/stores").status_code == 401
    assert client.put(f"{prefix}/theme/draft", json={}).status_code == 401
    paths = client.get("/openapi.json").json()["paths"]
    public_reads = {
        path: methods
        for path, methods in paths.items()
        if path.startswith("/api/v1/storefront") and not path.startswith("/api/v1/storefront/cart")
    }
    assert public_reads
    assert all(set(methods) <= {"get", "head", "parameters"} for methods in public_reads.values())
    resource_parameters = paths["/api/v1/admin/stores/{store_id}/storefront/resources"]["get"][
        "parameters"
    ]
    limit = next(parameter for parameter in resource_parameters if parameter["name"] == "limit")
    assert limit["schema"]["maximum"] == 50


def test_editor_context_contract_is_strict_and_contains_only_safe_selectors() -> None:
    context = StorefrontEditorContextResponse.model_validate(
        {
            "store_name": "Example Store",
            "authorization_scope": "store",
            "role": "viewer",
            "can_manage": False,
        }
    )
    assert context.can_manage is False
    with pytest.raises(ValidationError):
        StorefrontEditorContextResponse.model_validate(
            {**context.model_dump(), "database_role": "commerce_runtime"}
        )


async def test_stale_storefront_version_maps_to_structured_conflict() -> None:
    async def stale() -> None:
        raise StorefrontConfigurationConflictError

    with pytest.raises(HTTPException) as error:
        await _call(stale)
    assert error.value.status_code == 409
    assert error.value.detail == {"code": "stale_version"}


def test_default_document_contains_only_controlled_configuration() -> None:
    document = default_document("Example Store")
    serialized = document.model_dump(mode="json")
    assert serialized["branding"]["display_name"] == "Example Store"  # type: ignore[index]
    assert "css" not in str(serialized).casefold()
    assert "javascript" not in str(serialized).casefold()
