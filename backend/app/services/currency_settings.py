import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.currency import Currency
from app.repositories.currency_settings import (
    CurrencySettingsRepository,
    StoreCurrencyConfiguration,
)
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService

CURRENCY_CODE_PATTERN = re.compile(r"^[A-Z]{3}$")


class CurrencySettingsError(Exception):
    pass


class CurrencySettingsNotConfiguredError(CurrencySettingsError):
    pass


class CurrencySettingsAlreadyConfiguredError(CurrencySettingsError):
    pass


class CurrencyUnavailableError(CurrencySettingsError):
    pass


class StoreUnavailableError(CurrencySettingsError):
    pass


class CurrencySettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = CurrencySettingsRepository(session)
        self._audit = AuditService(session)

    async def search_storefront_currencies(
        self, *, context: StoreAccessContext, query: str, limit: int
    ) -> list[Currency]:
        context.require(Permission.STORE_SETTINGS_READ)
        return await self._repository.search_storefront_currencies(query=query, limit=limit)

    async def get_configuration(self, *, context: StoreAccessContext) -> StoreCurrencyConfiguration:
        context.require(Permission.STORE_SETTINGS_READ)
        configuration = await self._repository.get_configuration(context=context)
        if configuration is None:
            raise CurrencySettingsNotConfiguredError
        return configuration

    async def initialize(
        self, *, context: StoreAccessContext, currency_code: str
    ) -> StoreCurrencyConfiguration:
        context.require(Permission.STORE_SETTINGS_MANAGE)
        if CURRENCY_CODE_PATTERN.fullmatch(currency_code) is None:
            raise CurrencyUnavailableError
        if not await self._repository.lock_active_store(context=context):
            raise StoreUnavailableError
        if await self._repository.get_settings(context=context) is not None:
            raise CurrencySettingsAlreadyConfiguredError
        currency = await self._repository.get_active_storefront_currency(code=currency_code)
        if currency is None:
            raise CurrencyUnavailableError
        configuration = self._repository.add_initial_configuration(
            context=context, currency=currency
        )
        await self._session.flush()
        self._audit.record_store_event(
            context=context,
            action="store_currency.initialized",
            subject_type="store_currency_settings",
            subject_id=context.store_id,
        )
        return configuration
