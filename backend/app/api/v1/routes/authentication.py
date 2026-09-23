from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.database.session import get_auth_async_session_factory, get_auth_database_session
from app.schemas.authentication import AdminLoginRequest, AdminLoginResponse, AdminLogoutResponse
from app.security.principal import VerifiedPrincipal, require_verified_principal
from app.services.authentication import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AuthenticationService,
    InvalidCredentialsError,
    InvalidSessionError,
    LoginRateLimitedError,
)
from app.services.login_limit import LoginLimiter

router = APIRouter(prefix="/admin/auth", tags=["admin-authentication"])


def _set_session_cookies(
    response: JSONResponse,
    *,
    settings: Settings,
    token: str,
    csrf_token: str,
    expires_at: datetime,
) -> None:
    max_age = settings.admin_session_ttl_minutes * 60
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        expires=expires_at,
        path="/",
        secure=settings.secure_admin_cookies,
        httponly=True,
        samesite="strict",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        expires=expires_at,
        path="/",
        secure=settings.secure_admin_cookies,
        httponly=False,
        samesite="strict",
    )


def _clear_session_cookies(response: JSONResponse, *, settings: Settings) -> None:
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=settings.secure_admin_cookies,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME,
        path="/",
        secure=settings.secure_admin_cookies,
        httponly=False,
        samesite="strict",
    )


@router.post("/login", response_model=AdminLoginResponse)
async def login(
    request: Request,
    payload: AdminLoginRequest,
) -> JSONResponse:
    settings = get_settings()
    try:
        async with get_auth_async_session_factory().begin() as limit_session:
            retry_after = await LoginLimiter(limit_session, settings).check(request)
    except (SQLAlchemyError, OSError, TimeoutError, ValueError):
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Login temporarily unavailable"},
            headers={"Cache-Control": "no-store", "Retry-After": "5"},
        )
    if retry_after is not None:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": "Login temporarily unavailable"},
            headers={"Cache-Control": "no-store", "Retry-After": str(retry_after)},
        )
    authentication_error: InvalidCredentialsError | LoginRateLimitedError | None = None
    created = None
    try:
        async with get_auth_async_session_factory().begin() as session:
            try:
                created = await AuthenticationService(session, settings).login(
                    email=payload.email,
                    password=payload.password.get_secret_value(),
                )
            except (InvalidCredentialsError, LoginRateLimitedError) as error:
                authentication_error = error
    except (SQLAlchemyError, OSError, TimeoutError):
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Login temporarily unavailable"},
            headers={"Cache-Control": "no-store", "Retry-After": "5"},
        )
    if isinstance(authentication_error, InvalidCredentialsError):
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Invalid email or password"},
            headers={"Cache-Control": "no-store"},
        )
    if isinstance(authentication_error, LoginRateLimitedError):
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": "Login temporarily unavailable"},
            headers={
                "Cache-Control": "no-store",
                "Retry-After": str(authentication_error.retry_after_seconds),
            },
        )
    if created is None:
        raise RuntimeError("Authentication completed without a result")
    response = JSONResponse(
        status_code=status.HTTP_200_OK,
        content=AdminLoginResponse(
            status="authenticated", expires_at=created.expires_at
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )
    _set_session_cookies(
        response,
        settings=settings,
        token=created.token,
        csrf_token=created.csrf_token,
        expires_at=created.expires_at,
    )
    return response


@router.post("/logout", response_model=AdminLogoutResponse)
async def logout(
    request: Request,
    principal: Annotated[VerifiedPrincipal, Depends(require_verified_principal)],
    session: Annotated[AsyncSession, Depends(get_auth_database_session)],
) -> JSONResponse:
    settings = get_settings()
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    try:
        await AuthenticationService(session, settings).logout(
            token=token,
            principal=principal,
        )
    except InvalidSessionError:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Authentication required"},
            headers={"Cache-Control": "no-store"},
        )
    response = JSONResponse(
        status_code=status.HTTP_200_OK,
        content=AdminLogoutResponse(status="logged_out").model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )
    _clear_session_cookies(response, settings=settings)
    return response
