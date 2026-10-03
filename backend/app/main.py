from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.database.session import dispose_session_factories
from app.security.body_limit import BodyLimitMiddleware
from app.security.storefront_headers import StorefrontHeadersMiddleware


def create_application() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await dispose_session_factories()

    application = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(_, error: RequestValidationError) -> JSONResponse:
        details = [
            {key: value for key, value in item.items() if key in {"type", "loc", "msg"}}
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": details})

    application.add_middleware(
        BodyLimitMiddleware,
        maximum=settings.request_body_max_bytes,
        auth_maximum=settings.auth_body_max_bytes,
        media_maximum=settings.media_upload_max_bytes,
        cart_maximum=settings.cart_body_max_bytes,
        api_prefix=settings.api_v1_prefix,
    )
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.trusted_hosts or ["localhost", "127.0.0.1", "testserver"],
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["DELETE", "GET", "OPTIONS", "PATCH", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Media-Filename"],
    )
    application.add_middleware(
        StorefrontHeadersMiddleware,
        api_prefix=settings.api_v1_prefix,
    )
    application.include_router(api_router, prefix=settings.api_v1_prefix)
    return application


app = create_application()
