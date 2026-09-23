from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, Request, status


@dataclass(frozen=True, slots=True)
class VerifiedPrincipal:
    """Identity established by a trusted authentication integration."""

    user_id: UUID


async def require_verified_principal(request: Request) -> VerifiedPrincipal:
    """Resolve identity only from an opaque server-managed session."""

    from app.core.config import get_settings
    from app.database.session import get_auth_async_session_factory
    from app.services.authentication import (
        CSRF_COOKIE_NAME,
        CSRF_HEADER_NAME,
        SESSION_COOKIE_NAME,
        AuthenticationService,
        CsrfValidationError,
        InvalidSessionError,
    )

    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_header = request.headers.get(CSRF_HEADER_NAME)
    failure: HTTPException | None = None
    principal: VerifiedPrincipal | None = None
    async with get_auth_async_session_factory().begin() as session:
        try:
            principal = await AuthenticationService(session, get_settings()).resolve_principal(
                token=token,
                request_method=request.method,
                csrf_cookie=csrf_cookie,
                csrf_header=csrf_header,
            )
        except CsrfValidationError:
            failure = HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed",
            )
        except InvalidSessionError:
            failure = HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
            )
    if failure is not None:
        raise failure
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return principal
