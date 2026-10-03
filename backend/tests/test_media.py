"""Unit checks for media input boundaries and local storage isolation."""

import hashlib
import io
import os
import random
import runpy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr, ValidationError
from sqlalchemy import Table
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.core.config import Settings
from app.main import create_application
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.schemas.media import GalleryItemInput, ReplaceProductGalleryRequest
from app.services import media_image
from app.services.media_image import MediaValidationError, sanitize_image
from app.services.media_storage import LocalMediaStorage, MediaStorageError


def _image(format_name: str, size: tuple[int, int] = (4, 4)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, "red").save(output, format=format_name)
    return output.getvalue()


@pytest.mark.parametrize(
    ("format_name", "filename", "mime_type"),
    [
        ("JPEG", "photo.jpg", "image/jpeg"),
        ("PNG", "photo.png", "image/png"),
        ("WEBP", "photo.webp", "image/webp"),
    ],
)
def test_supported_rasters_are_decoded_and_reencoded(
    format_name: str, filename: str, mime_type: str
) -> None:
    result = sanitize_image(_image(format_name), filename, mime_type)
    assert result.mime_type == mime_type
    assert result.width == result.height == 4
    with Image.open(io.BytesIO(result.content)) as decoded:
        assert decoded.format == format_name


@pytest.mark.parametrize(
    ("content", "filename", "mime_type"),
    [
        (b"<svg onload='alert(1)'/>", "art.svg", "image/svg+xml"),
        (b"<script>bad()</script>", "art.png", "image/png"),
        (b"MZ", "art.jpg", "image/jpeg"),
        (_image("PNG"), "art.jpg", "image/jpeg"),
        (_image("JPEG"), "art.jpg", "image/png"),
        (_image("PNG"), "../art.png", "image/png"),
        (_image("PNG"), "..\\art.png", "image/png"),
        (_image("PNG")[:24], "art.png", "image/png"),
    ],
)
def test_unsupported_or_mismatched_content_is_rejected(
    content: bytes, filename: str, mime_type: str
) -> None:
    with pytest.raises(MediaValidationError) as error:
        sanitize_image(content, filename, mime_type)
    assert "art" not in str(error.value)
    assert "script" not in str(error.value)


def test_oversized_upload_dimensions_and_bomb(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(MediaValidationError, match="rejected") as oversize:
        sanitize_image(b"x" * (media_image.MAX_UPLOAD_BYTES + 1), "a.jpg", "image/jpeg")
    assert oversize.value.code == "too_large"
    with pytest.raises(MediaValidationError) as dimensions:
        sanitize_image(_image("PNG", (4097, 1)), "a.png", "image/png")
    assert dimensions.value.code == "too_large"
    monkeypatch.setattr(media_image, "MAX_PIXELS", 1)
    with pytest.raises(MediaValidationError) as bomb:
        sanitize_image(_image("PNG", (4, 4)), "a.png", "image/png")
    assert bomb.value.code == "invalid_image"


def test_reencoded_output_obeys_configured_upload_limit() -> None:
    image = Image.new("RGB", (48, 48))
    generator = random.Random(3)
    image.putdata(
        [
            (generator.randrange(256), generator.randrange(256), generator.randrange(256))
            for _ in range(48 * 48)
        ]
    )
    output = io.BytesIO()
    image.save(output, format="WEBP", quality=1, method=6)
    content = output.getvalue()
    assert len(content) < 1024
    assert len(sanitize_image(content, "a.webp", "image/webp").content) > 1024
    with pytest.raises(MediaValidationError) as error:
        sanitize_image(content, "a.webp", "image/webp", max_bytes=1024)
    assert error.value.code == "too_large"


def test_animated_image_and_exif_are_rejected_or_stripped() -> None:
    animated = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(
        animated,
        format="WEBP",
        save_all=True,
        append_images=[Image.new("RGB", (2, 2), "blue")],
        duration=100,
    )
    with pytest.raises(MediaValidationError):
        sanitize_image(animated.getvalue(), "animated.webp", "image/webp")
    exif = Image.Exif()
    exif[0x010E] = "PRIVATE-METADATA"
    image = io.BytesIO()
    Image.new("RGB", (3, 3), "red").save(image, format="JPEG", exif=exif)
    sanitized = sanitize_image(image.getvalue(), "photo.jpeg", "image/jpeg")
    assert b"PRIVATE-METADATA" not in sanitized.content
    with Image.open(io.BytesIO(sanitized.content)) as decoded:
        assert not decoded.getexif()


def test_local_storage_rejects_traversal_and_does_not_expose_paths(tmp_path: Path) -> None:
    settings = Settings(media_local_root=tmp_path / "media")
    storage = LocalMediaStorage(settings)
    for key in ("../secret.jpg", "/etc/passwd", "a/../../b.png", "a\\b.jpg"):
        with pytest.raises(MediaStorageError) as error:
            storage.read(key)
        assert str(tmp_path) not in str(error.value)
    key = storage.generate_key("jpg")
    storage.write(key, b"safe")
    assert storage.available(key, 4, hashlib.sha256(b"safe").hexdigest())
    assert not storage.available(key, 4, "0" * 64)
    assert storage.read(key) == b"safe"
    storage.delete(key)
    assert not storage.available(key, 4, hashlib.sha256(b"safe").hexdigest())


def test_local_storage_removes_temporary_file_after_install_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalMediaStorage(Settings(media_local_root=tmp_path / "media"))
    key = storage.generate_key("png")

    def fail_link(_source: Path, _target: Path) -> None:
        raise OSError("E:\\private\\secret")

    monkeypatch.setattr(os, "link", fail_link)
    with pytest.raises(MediaStorageError) as error:
        storage.write(key, b"safe")
    assert "private" not in str(error.value)
    assert not list((storage.root / key.split("/", 1)[0]).iterdir())


def test_production_local_media_requires_explicit_protected_root() -> None:
    base = {
        "environment": "production",
        "database_url": "postgresql+asyncpg://commerce_runtime:UnitPass9Q7z@db/commerce",
        "auth_database_url": "postgresql+asyncpg://commerce_auth:UnitPass9Q7z@db/commerce",
        "storefront_database_url": (
            "postgresql+asyncpg://commerce_storefront_app:UnitPass9Q7z@db/commerce"
        ),
        "cart_database_url": ("postgresql+asyncpg://commerce_cart_app:CartPass8M4x@db/commerce"),
        "trusted_hosts": ["api.example.com"],
        "cors_origins": ["https://admin.example.com"],
        "login_limit_hmac_key": "A7f9K2m4Z8q1R5s3T6u0V4w8X2y9B7c3D5e",
    }
    with pytest.raises(ValidationError, match="protected local storage"):
        Settings.model_validate(base)
    with pytest.raises(ValidationError, match="unsafe"):
        Settings.model_validate(
            base
            | {
                "media_allow_local_in_production": True,
                "media_local_root": Path(__file__).resolve().parents[2] / "media",
            }
        )


def test_local_provider_fails_closed_when_host_permissions_cannot_be_verified() -> None:
    if os.name == "posix":
        pytest.skip("POSIX local root ownership is checked at runtime")
    settings = Settings(
        environment="production",
        database_url="postgresql+asyncpg://commerce_runtime:UnitPass9Q7z@db/commerce",
        auth_database_url="postgresql+asyncpg://commerce_auth:UnitPass9Q7z@db/commerce",
        storefront_database_url=(
            "postgresql+asyncpg://commerce_storefront_app:UnitPass9Q7z@db/commerce"
        ),
        cart_database_url=("postgresql+asyncpg://commerce_cart_app:CartPass8M4x@db/commerce"),
        trusted_hosts=["api.example.com"],
        cors_origins=["https://admin.example.com"],
        login_limit_hmac_key=SecretStr("A7f9K2m4Z8q1R5s3T6u0V4w8X2y9B7c3D5e"),
        media_allow_local_in_production=True,
        media_local_root=Path(Path(__file__).resolve().anchor) / "commerce-media-test",
    )
    with pytest.raises(MediaStorageError, match="unsafe"):
        LocalMediaStorage(settings)


def test_gallery_schema_trims_alt_text_and_rejects_duplicate_assets() -> None:
    from uuid import uuid4

    asset_id = uuid4()
    item = GalleryItemInput(asset_id=asset_id, alt_text="  A chair  ")
    assert item.alt_text == "A chair"
    with pytest.raises(ValidationError):
        ReplaceProductGalleryRequest(
            expected_version=1, primary_asset_id=asset_id, items=[item, item]
        )


def test_migration_0012_ddl_matches_media_metadata() -> None:
    migration = runpy.run_path(
        str(
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0012_product_and_variant_media.py"
        )
    )
    dialect = postgresql.dialect()
    statements = []
    for model in (MediaAsset, ProductMediaAssignment, VariantMediaAssignment):
        table = model.__table__
        assert isinstance(table, Table)
        statements.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";")
        statements.extend(
            str(CreateIndex(index).compile(dialect=dialect)).strip() + ";"
            for index in sorted(table.indexes, key=lambda item: str(item.name))
        )
    assert migration["DDL"] == tuple(statements)


def test_media_routes_require_administrator_authentication() -> None:
    from uuid import uuid4

    client = TestClient(create_application())
    path = f"/api/v1/admin/stores/{uuid4()}/media"
    assert client.get(path).status_code == 401
    response = client.post(
        path,
        content=_image("PNG"),
        headers={"Content-Type": "image/png", "X-Media-Filename": "image.png"},
    )
    assert response.status_code == 401
    assert "image.png" not in response.text
