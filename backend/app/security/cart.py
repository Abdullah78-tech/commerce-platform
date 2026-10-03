"""Anonymous cart token, CSRF, and same-origin security primitives."""

import hashlib
import re
import secrets
from hmac import compare_digest
from urllib.parse import urlsplit

from fastapi import Request

from app.core.config import Settings
from app.services.storefront_domain import ResolvedStorefront

CART_COOKIE_NAME = "commerce_cart"
CART_CSRF_COOKIE_NAME = "commerce_cart_csrf"
CART_CSRF_HEADER_NAME = "X-Cart-CSRF-Token"
IDEMPOTENCY_HEADER_NAME = "Idempotency-Key"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


class CartRequestSecurityError(ValueError):
    pass


def generate_cart_secret() -> str:
    return secrets.token_urlsafe(32)


def valid_cart_secret(value: str | None) -> bool:
    return value is not None and _TOKEN.fullmatch(value) is not None


def cart_secret_digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def secrets_match(value: str, expected_digest: str) -> bool:
    return compare_digest(cart_secret_digest(value), expected_digest)


def _single_header(request: Request, name: bytes) -> str:
    values = [
        value.decode("latin-1")
        for key, value in request.scope.get("headers", [])
        if key.lower() == name
    ]
    if len(values) != 1:
        raise CartRequestSecurityError
    return values[0]


def _optional_single_header(request: Request, name: bytes) -> str | None:
    values = [
        value.decode("latin-1")
        for key, value in request.scope.get("headers", [])
        if key.lower() == name
    ]
    if len(values) > 1:
        raise CartRequestSecurityError
    return values[0] if values else None


def cart_cookie_tokens(request: Request, *, required: bool) -> tuple[str | None, str | None]:
    raw_cookie = _optional_single_header(request, b"cookie")
    if raw_cookie is None:
        if required:
            raise CartRequestSecurityError
        return None, None
    values: dict[str, list[str]] = {
        CART_COOKIE_NAME: [],
        CART_CSRF_COOKIE_NAME: [],
    }
    for component in raw_cookie.split(";"):
        name, separator, value = component.strip().partition("=")
        if separator and name in values:
            values[name].append(value)
    if any(len(found) > 1 for found in values.values()):
        raise CartRequestSecurityError
    cart_token = values[CART_COOKIE_NAME][0] if values[CART_COOKIE_NAME] else None
    csrf_token = values[CART_CSRF_COOKIE_NAME][0] if values[CART_CSRF_COOKIE_NAME] else None
    if required and (cart_token is None or csrf_token is None):
        raise CartRequestSecurityError
    return cart_token, csrf_token


def cart_csrf_header(request: Request) -> str:
    return _single_header(request, CART_CSRF_HEADER_NAME.lower().encode("ascii"))


def validate_same_origin(request: Request, context: ResolvedStorefront, settings: Settings) -> None:
    fetch_site = _optional_single_header(request, b"sec-fetch-site")
    if fetch_site is not None and fetch_site.casefold() != "same-origin":
        raise CartRequestSecurityError
    origin = _single_header(request, b"origin")
    if origin != origin.strip() or "\\" in origin or any(ord(char) < 32 for char in origin):
        raise CartRequestSecurityError
    parsed = urlsplit(origin)
    if (
        not parsed.scheme
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise CartRequestSecurityError
    scheme = parsed.scheme.casefold()
    if settings.environment == "production":
        if scheme != "https" or parsed.port not in {None, 443}:
            raise CartRequestSecurityError
    elif scheme not in {"http", "https"}:
        raise CartRequestSecurityError
    hostname = parsed.hostname.casefold().rstrip(".")
    if hostname != context.request_hostname:
        raise CartRequestSecurityError
    peer = request.client.host if request.client is not None else ""
    if peer not in settings.trusted_proxy_addresses:
        host = _single_header(request, b"host")
        if (
            host != host.strip()
            or any(character in host for character in "/\\@?#")
            or any(ord(character) < 33 or ord(character) == 127 for character in host)
        ):
            raise CartRequestSecurityError
        host_name = host
        host_port: int | None = None
        if ":" in host:
            if host.count(":") != 1:
                raise CartRequestSecurityError
            host_name, port_text = host.rsplit(":", 1)
            if not port_text.isascii() or not port_text.isdigit():
                raise CartRequestSecurityError
            host_port = int(port_text)
            if not 1 <= host_port <= 65535:
                raise CartRequestSecurityError
        try:
            normalized_host = host_name.rstrip(".").encode("idna").decode("ascii").casefold()
        except UnicodeError:
            raise CartRequestSecurityError from None
        if normalized_host != context.request_hostname:
            raise CartRequestSecurityError
        expected_port = host_port or (443 if scheme == "https" else 80)
        if (parsed.port or (443 if scheme == "https" else 80)) != expected_port:
            raise CartRequestSecurityError


def validate_cart_csrf(
    csrf_cookie: str | None, csrf_header: str | None, expected_digest: str
) -> None:
    if not valid_cart_secret(csrf_cookie) or not valid_cart_secret(csrf_header):
        raise CartRequestSecurityError
    assert csrf_cookie is not None and csrf_header is not None
    if not compare_digest(cart_secret_digest(csrf_cookie), cart_secret_digest(csrf_header)):
        raise CartRequestSecurityError
    if not secrets_match(csrf_cookie, expected_digest):
        raise CartRequestSecurityError


def validate_cart_csrf_pair(csrf_cookie: str | None, csrf_header: str | None) -> str:
    if not valid_cart_secret(csrf_cookie) or not valid_cart_secret(csrf_header):
        raise CartRequestSecurityError
    assert csrf_cookie is not None and csrf_header is not None
    if not compare_digest(cart_secret_digest(csrf_cookie), cart_secret_digest(csrf_header)):
        raise CartRequestSecurityError
    return csrf_cookie
