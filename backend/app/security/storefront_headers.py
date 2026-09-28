"""Cache and disclosure controls for every public storefront response."""

import json
from collections.abc import Iterable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

STOREFRONT_VARY_HEADERS = ("Host", "Forwarded", "X-Forwarded-Host")
STOREFRONT_CONTENT_SECURITY_POLICY = "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"


def _merge_vary(existing: str | None, required: Iterable[str]) -> str:
    values: list[str] = []
    seen: set[str] = set()
    for value in (*((existing or "").split(",")), *required):
        normalized = value.strip()
        key = normalized.casefold()
        if normalized and key not in seen:
            values.append(normalized)
            seen.add(key)
    return ", ".join(values)


class StorefrontHeadersMiddleware:
    """Apply storefront cache isolation even when routing or dependencies fail."""

    def __init__(self, app: ASGIApp, *, api_prefix: str) -> None:
        self.app = app
        self.path = f"{api_prefix.rstrip('/')}/storefront"

    def _matches(self, scope: Scope) -> bool:
        path = scope.get("path", "")
        return path == self.path or path.startswith(f"{self.path}/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._matches(scope):
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = int(message["status"])
                raw_headers = list(message.get("headers", []))
                headers = {
                    key.decode("latin-1").casefold(): value.decode("latin-1")
                    for key, value in raw_headers
                }
                replacements = {
                    "content-security-policy": STOREFRONT_CONTENT_SECURITY_POLICY,
                    "vary": _merge_vary(headers.get("vary"), STOREFRONT_VARY_HEADERS),
                    "x-content-type-options": "nosniff",
                }
                if status >= 400 or "cache-control" not in headers:
                    replacements["cache-control"] = "no-store"
                replaced = set(replacements)
                raw_headers = [
                    (key, value)
                    for key, value in raw_headers
                    if key.decode("latin-1").casefold() not in replaced
                ]
                raw_headers.extend(
                    (key.encode("latin-1"), value.encode("latin-1"))
                    for key, value in replacements.items()
                )
                message["headers"] = raw_headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            if response_started:
                raise
            body = json.dumps(
                {"detail": {"code": "storefront_unavailable"}},
                separators=(",", ":"),
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"cache-control", b"no-store"),
                        (
                            b"content-security-policy",
                            STOREFRONT_CONTENT_SECURITY_POLICY.encode("ascii"),
                        ),
                        (
                            b"vary",
                            b"Host, Forwarded, X-Forwarded-Host",
                        ),
                        (b"x-content-type-options", b"nosniff"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
