import ipaddress

from fastapi import HTTPException, Request

from app.core.config import Settings


def client_address(request: Request, settings: Settings) -> str:
    peer = request.client.host if request.client else ""
    try:
        normalized_peer = str(ipaddress.ip_address(peer))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid client address") from None
    if normalized_peer not in settings.trusted_proxy_addresses:
        return normalized_peer

    # The trusted ingress must replace inbound X-Forwarded-For with one IP literal.
    values = request.headers.getlist("x-forwarded-for")
    if len(values) != 1 or "," in values[0] or request.headers.get("forwarded"):
        raise HTTPException(status_code=400, detail="Invalid forwarding headers")
    try:
        return str(ipaddress.ip_address(values[0].strip()))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid forwarding headers") from None
