"""Authenticated store-scoped storefront presentation administration."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.database.session import get_database_session
from app.schemas.storefront_admin import (
    BrandingDraftResponse,
    BrandingDraftUpdate,
    HomepageDraftResponse,
    HomepageDraftUpdate,
    NavigationDraftResponse,
    NavigationDraftUpdate,
    PublicStorefrontPresentation,
    StorefrontDocumentResponse,
    StorefrontEditorContextResponse,
    StorefrontEditorResourcePage,
    StorefrontValidationResponse,
    StorefrontVersionRequest,
    ThemeDraftResponse,
    ThemeDraftUpdate,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.storefront_configuration import (
    StorefrontConfigurationConflictError,
    StorefrontConfigurationNotFoundError,
    StorefrontConfigurationService,
    StorefrontConfigurationValidationError,
)

router = APIRouter(prefix="/admin/stores/{store_id}/storefront", tags=["admin-storefront"])
ReadContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.PRODUCT_READ))
]
ManageContext = Annotated[
    StoreAccessContext, Depends(require_store_permission(Permission.STOREFRONT_MANAGE))
]
DatabaseSession = Annotated[AsyncSession, Depends(get_database_session)]


async def _call[T](operation: Callable[[], Awaitable[T]]) -> T:
    try:
        return await operation()
    except StorefrontConfigurationNotFoundError:
        raise HTTPException(
            status_code=404, detail={"code": "storefront_configuration_not_found"}
        ) from None
    except StorefrontConfigurationConflictError:
        raise HTTPException(status_code=409, detail={"code": "stale_version"}) from None
    except StorefrontConfigurationValidationError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "storefront_configuration_invalid", "message": str(error)},
        ) from None


@router.get("/editor-context", response_model=StorefrontEditorContextResponse)
async def get_storefront_editor_context(
    context: ReadContext, session: DatabaseSession
) -> StorefrontEditorContextResponse:
    return await _call(lambda: StorefrontConfigurationService(session).editor_context(context))


@router.get("/resources", response_model=StorefrontEditorResourcePage)
async def get_storefront_editor_resources(
    context: ReadContext,
    session: DatabaseSession,
    resource_type: Annotated[Literal["media", "product", "category", "collection"], Query()],
    limit: Annotated[int, Query(ge=1, le=50)] = 24,
    search: Annotated[str | None, Query(max_length=100)] = None,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    selected: Annotated[list[UUID] | None, Query(max_length=30)] = None,
) -> StorefrontEditorResourcePage:
    return await _call(
        lambda: StorefrontConfigurationService(session).editor_resources(
            context,
            resource_type=resource_type,
            limit=limit,
            search=search,
            cursor=cursor,
            selected=[] if selected is None else selected,
        )
    )


@router.get("/branding/draft", response_model=BrandingDraftResponse)
async def get_branding_draft(
    context: ReadContext, session: DatabaseSession
) -> BrandingDraftResponse:
    response = await _call(lambda: StorefrontConfigurationService(session).draft(context))
    return BrandingDraftResponse(version=response.version, branding=response.document.branding)


@router.put("/branding/draft", response_model=BrandingDraftResponse)
async def update_branding_draft(
    payload: BrandingDraftUpdate, context: ManageContext, session: DatabaseSession
) -> BrandingDraftResponse:
    response = await _call(
        lambda: StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=payload.expected_version,
            section="branding",
            value=payload.branding,
        )
    )
    return BrandingDraftResponse(version=response.version, branding=response.document.branding)


@router.get("/theme/draft", response_model=ThemeDraftResponse)
async def get_theme_draft(context: ReadContext, session: DatabaseSession) -> ThemeDraftResponse:
    response = await _call(lambda: StorefrontConfigurationService(session).draft(context))
    return ThemeDraftResponse(version=response.version, theme=response.document.theme)


@router.put("/theme/draft", response_model=ThemeDraftResponse)
async def update_theme_draft(
    payload: ThemeDraftUpdate, context: ManageContext, session: DatabaseSession
) -> ThemeDraftResponse:
    response = await _call(
        lambda: StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=payload.expected_version,
            section="theme",
            value=payload.theme,
        )
    )
    return ThemeDraftResponse(version=response.version, theme=response.document.theme)


@router.get("/navigation/draft", response_model=NavigationDraftResponse)
async def get_navigation_draft(
    context: ReadContext, session: DatabaseSession
) -> NavigationDraftResponse:
    response = await _call(lambda: StorefrontConfigurationService(session).draft(context))
    return NavigationDraftResponse(
        version=response.version, navigation=response.document.navigation
    )


@router.put("/navigation/draft", response_model=NavigationDraftResponse)
async def update_navigation_draft(
    payload: NavigationDraftUpdate, context: ManageContext, session: DatabaseSession
) -> NavigationDraftResponse:
    response = await _call(
        lambda: StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=payload.expected_version,
            section="navigation",
            value=payload.navigation,
        )
    )
    return NavigationDraftResponse(
        version=response.version, navigation=response.document.navigation
    )


@router.get("/homepage/draft", response_model=HomepageDraftResponse)
async def get_homepage_draft(
    context: ReadContext, session: DatabaseSession
) -> HomepageDraftResponse:
    response = await _call(lambda: StorefrontConfigurationService(session).draft(context))
    return HomepageDraftResponse(version=response.version, homepage=response.document.homepage)


@router.put("/homepage/draft", response_model=HomepageDraftResponse)
async def update_homepage_draft(
    payload: HomepageDraftUpdate, context: ManageContext, session: DatabaseSession
) -> HomepageDraftResponse:
    response = await _call(
        lambda: StorefrontConfigurationService(session).replace_section(
            context,
            expected_version=payload.expected_version,
            section="homepage",
            value=payload.homepage,
        )
    )
    return HomepageDraftResponse(version=response.version, homepage=response.document.homepage)


@router.post("/validate", response_model=StorefrontValidationResponse)
async def validate_storefront_draft(
    payload: StorefrontVersionRequest, context: ReadContext, session: DatabaseSession
) -> StorefrontValidationResponse:
    return await _call(
        lambda: StorefrontConfigurationService(session).validate(context, payload.expected_version)
    )


@router.get("/preview", response_model=PublicStorefrontPresentation)
async def preview_storefront_draft(
    context: ReadContext,
    session: DatabaseSession,
    expected_version: Annotated[int, Query(ge=0)],
) -> PublicStorefrontPresentation:
    return await _call(
        lambda: StorefrontConfigurationService(session).preview(context, expected_version)
    )


@router.post("/publish", response_model=StorefrontDocumentResponse)
async def publish_storefront_draft(
    payload: StorefrontVersionRequest, context: ManageContext, session: DatabaseSession
) -> StorefrontDocumentResponse:
    return await _call(
        lambda: StorefrontConfigurationService(session).publish(context, payload.expected_version)
    )


@router.get("/published", response_model=StorefrontDocumentResponse)
async def get_published_storefront(
    context: ReadContext, session: DatabaseSession
) -> StorefrontDocumentResponse:
    return await _call(lambda: StorefrontConfigurationService(session).published(context))
