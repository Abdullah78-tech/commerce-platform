from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import require_store_permission
from app.database.session import get_database_session
from app.repositories.currency_settings import StoreCurrencyConfiguration
from app.schemas.currency_settings import (
    CurrencyClassification,
    CurrencyResponse,
    CurrencySearchResponse,
    InitializeStoreCurrencyRequest,
    StoreCurrencySettingsResponse,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.currency_settings import (
    CurrencySettingsAlreadyConfiguredError,
    CurrencySettingsNotConfiguredError,
    CurrencySettingsService,
    CurrencyUnavailableError,
    StoreUnavailableError,
)

router = APIRouter(
    prefix="/admin/stores/{store_id}/currency-settings",
    tags=["admin-currency-settings"],
)

require_settings_read = require_store_permission(Permission.STORE_SETTINGS_READ)
require_settings_manage = require_store_permission(Permission.STORE_SETTINGS_MANAGE)


def _currency_response(configuration: StoreCurrencyConfiguration) -> StoreCurrencySettingsResponse:
    return StoreCurrencySettingsResponse(
        store_id=configuration.settings.store_id,
        default_currency=CurrencyResponse(
            code=configuration.currency.code,
            numeric_code=configuration.currency.numeric_code,
            name=configuration.currency.name,
            minor_unit_count=configuration.currency.minor_unit_count,
            classification=cast(CurrencyClassification, configuration.currency.classification),
            is_storefront_selectable=configuration.currency.is_storefront_selectable,
        ),
        default_price_list_id=configuration.default_price_list.id,
        configured_at=configuration.settings.created_at,
    )


@router.get("/currencies", response_model=CurrencySearchResponse)
async def search_currencies(
    context: Annotated[StoreAccessContext, Depends(require_settings_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
    query: Annotated[str, Query(alias="q", max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> CurrencySearchResponse:
    currencies = await CurrencySettingsService(session).search_storefront_currencies(
        context=context, query=query, limit=limit
    )
    return CurrencySearchResponse(
        items=[
            CurrencyResponse(
                code=currency.code,
                numeric_code=currency.numeric_code,
                name=currency.name,
                minor_unit_count=currency.minor_unit_count,
                classification=cast(CurrencyClassification, currency.classification),
                is_storefront_selectable=currency.is_storefront_selectable,
            )
            for currency in currencies
        ]
    )


@router.get("", response_model=StoreCurrencySettingsResponse)
async def get_currency_settings(
    context: Annotated[StoreAccessContext, Depends(require_settings_read)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> StoreCurrencySettingsResponse:
    try:
        configuration = await CurrencySettingsService(session).get_configuration(context=context)
    except CurrencySettingsNotConfiguredError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Store currency settings are not configured",
        ) from None
    return _currency_response(configuration)


@router.post(
    "/initialize",
    response_model=StoreCurrencySettingsResponse,
    status_code=status.HTTP_201_CREATED,
)
async def initialize_currency_settings(
    payload: InitializeStoreCurrencyRequest,
    context: Annotated[StoreAccessContext, Depends(require_settings_manage)],
    session: Annotated[AsyncSession, Depends(get_database_session)],
) -> StoreCurrencySettingsResponse:
    try:
        configuration = await CurrencySettingsService(session).initialize(
            context=context, currency_code=payload.currency_code
        )
    except CurrencySettingsAlreadyConfiguredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Store currency settings are already configured",
        ) from None
    except CurrencyUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Currency is not available",
        ) from None
    except StoreUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Store access denied",
        ) from None
    return _currency_response(configuration)
