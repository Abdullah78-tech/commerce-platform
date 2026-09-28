"""Strict public hostname normalization and trusted-proxy handling."""

import re
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.database.session import get_storefront_database_session
from app.repositories.storefront import StorefrontRepository

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


class StorefrontDomainError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ResolvedStorefront:
    store_id: UUID
    name: str
    slug: str
    canonical_hostname: str
    request_hostname: str

    @property
    def cache_identity(self) -> str:
        return self.canonical_hostname


def normalize_hostname(authority: str) -> str:
    """Normalize a hostname authority while rejecting URL and header confusion."""
    if (
        not authority
        or len(authority) > 320
        or authority != authority.strip()
        or any(ord(character) < 33 or ord(character) == 127 for character in authority)
        or any(character in authority for character in "/\\@?#")
        or authority.startswith("[")
    ):
        raise StorefrontDomainError
    host = authority
    if ":" in authority:
        if authority.count(":") != 1:
            raise StorefrontDomainError
        host, port_text = authority.rsplit(":", 1)
        if not port_text.isascii() or not port_text.isdigit():
            raise StorefrontDomainError
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise StorefrontDomainError
    host = host.rstrip(".").casefold()
    if not host or len(host) > 253:
        raise StorefrontDomainError
    try:
        ascii_host = host.encode("idna").decode("ascii").casefold()
    except UnicodeError:
        raise StorefrontDomainError from None
    labels = ascii_host.split(".")
    if len(labels) < 2 or any(_LABEL.fullmatch(label) is None for label in labels):
        raise StorefrontDomainError
    return ascii_host


def _normalize_request_hostname(authority: str, settings: Settings) -> str:
    try:
        normalized = normalize_hostname(authority)
        if (
            normalized.endswith(".test") or normalized.endswith(".localhost")
        ) and normalized not in settings.storefront_local_domain_map:
            raise StorefrontDomainError
        return normalized
    except StorefrontDomainError:
        # Development aliases remain explicit: accepting a syntactically safe local
        # name here does not resolve it unless it is present in the configured map.
        candidate = authority
        if ":" in candidate:
            if candidate.count(":") != 1:
                raise
            candidate, port_text = candidate.rsplit(":", 1)
            if not port_text.isascii() or not port_text.isdigit():
                raise
            port = int(port_text)
            if not 1 <= port <= 65535:
                raise
        candidate = candidate.rstrip(".").casefold()
        if (
            candidate not in settings.storefront_local_domain_map
            or any(character in candidate for character in "/\\@?#")
            or any(ord(character) < 33 or ord(character) == 127 for character in candidate)
        ):
            raise
        return candidate


def _raw_headers(request: Request, name: bytes) -> list[str]:
    values: list[str] = []
    for key, value in request.scope.get("headers", []):
        if key.lower() == name:
            try:
                values.append(value.decode("latin-1"))
            except UnicodeDecodeError:
                raise StorefrontDomainError from None
    return values


def _forwarded_host(value: str) -> str:
    if "," in value:
        raise StorefrontDomainError
    hosts: list[str] = []
    for field in value.split(";"):
        name, separator, raw = field.strip().partition("=")
        if separator and name.casefold() == "host":
            if raw.startswith('"') or raw.endswith('"'):
                if len(raw) < 2 or not raw.startswith('"') or not raw.endswith('"'):
                    raise StorefrontDomainError
                raw = raw[1:-1]
                if "\\" in raw:
                    raise StorefrontDomainError
            hosts.append(raw)
    if len(hosts) != 1:
        raise StorefrontDomainError
    return hosts[0]


def request_hostname(request: Request, settings: Settings) -> str:
    host_headers = _raw_headers(request, b"host")
    if len(host_headers) != 1:
        raise StorefrontDomainError
    candidates = [host_headers[0]]
    peer = request.client.host if request.client is not None else ""
    if peer in settings.trusted_proxy_addresses:
        forwarded = _raw_headers(request, b"forwarded")
        forwarded_host = _raw_headers(request, b"x-forwarded-host")
        if len(forwarded) > 1 or len(forwarded_host) > 1:
            raise StorefrontDomainError
        trusted_candidates: list[str] = []
        if forwarded:
            trusted_candidates.append(_forwarded_host(forwarded[0]))
        if forwarded_host:
            if "," in forwarded_host[0]:
                raise StorefrontDomainError
            trusted_candidates.append(forwarded_host[0])
        if trusted_candidates:
            normalized = {
                _normalize_request_hostname(value, settings) for value in trusted_candidates
            }
            if len(normalized) != 1:
                raise StorefrontDomainError
            return normalized.pop()
    return _normalize_request_hostname(candidates[0], settings)


async def resolve_storefront(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_storefront_database_session)],
) -> ResolvedStorefront:
    settings = get_settings()
    try:
        requested = request_hostname(request, settings)
        canonical = settings.storefront_local_domain_map.get(requested, requested)
        canonical = normalize_hostname(canonical)
        rows = await StorefrontRepository(session).resolve_domain(canonical)
        if len(rows) != 1:
            raise StorefrontDomainError
        store, domain = rows[0]
        return ResolvedStorefront(
            store_id=store.id,
            name=store.name,
            slug=store.slug,
            canonical_hostname=domain.hostname,
            request_hostname=requested,
        )
    except StorefrontDomainError:
        raise HTTPException(status_code=404, detail={"code": "storefront_not_found"}) from None
