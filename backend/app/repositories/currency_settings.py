from dataclasses import dataclass

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.currency import Currency
from app.models.price_list import PriceList
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_enabled_currency import StoreEnabledCurrency
from app.security.context import StoreAccessContext


@dataclass(frozen=True, slots=True)
class StoreCurrencyConfiguration:
    settings: StoreCurrencySettings
    currency: Currency
    default_price_list: PriceList


class CurrencySettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search_storefront_currencies(self, *, query: str, limit: int) -> list[Currency]:
        statement = select(Currency).where(
            Currency.is_active.is_(True),
            Currency.is_storefront_selectable.is_(True),
        )
        normalized = query.strip()
        if normalized:
            escaped = self._escape_like(normalized.casefold())
            upper = self._escape_like(normalized.upper())
            statement = statement.where(
                or_(
                    Currency.code.like(f"{upper}%", escape="\\"),
                    func.lower(Currency.name).like(f"%{escaped}%", escape="\\"),
                )
            ).order_by(
                case(
                    (Currency.code == normalized.upper(), 0),
                    (Currency.code.like(f"{upper}%", escape="\\"), 1),
                    else_=2,
                ),
                Currency.name,
                Currency.code,
            )
        else:
            statement = statement.order_by(Currency.code)
        result = await self._session.scalars(statement.limit(limit))
        return list(result)

    async def get_active_storefront_currency(self, *, code: str) -> Currency | None:
        return await self._session.scalar(
            select(Currency).where(
                Currency.code == code,
                Currency.is_active.is_(True),
                Currency.is_storefront_selectable.is_(True),
            )
        )

    async def lock_active_store(self, *, context: StoreAccessContext) -> bool:
        return (
            await self._session.scalar(
                select(Store.id)
                .where(
                    Store.id == context.store_id,
                    Store.status == "active",
                    Store.deleted_at.is_(None),
                )
                .with_for_update()
            )
            is not None
        )

    async def get_settings(self, *, context: StoreAccessContext) -> StoreCurrencySettings | None:
        return await self._session.scalar(
            select(StoreCurrencySettings).where(StoreCurrencySettings.store_id == context.store_id)
        )

    async def get_configuration(
        self, *, context: StoreAccessContext
    ) -> StoreCurrencyConfiguration | None:
        settings = await self.get_settings(context=context)
        if settings is None:
            return None
        currency = await self._session.get(Currency, settings.default_currency_code)
        price_list = await self._session.scalar(
            select(PriceList).where(
                PriceList.store_id == context.store_id,
                PriceList.is_default.is_(True),
                PriceList.status == "active",
                PriceList.archived_at.is_(None),
            )
        )
        if currency is None or price_list is None:
            raise RuntimeError("Store currency configuration is incomplete")
        return StoreCurrencyConfiguration(settings, currency, price_list)

    def add_initial_configuration(
        self, *, context: StoreAccessContext, currency: Currency
    ) -> StoreCurrencyConfiguration:
        settings = StoreCurrencySettings(
            store_id=context.store_id,
            default_currency_code=currency.code,
            configured_by_user_id=context.principal_user_id,
        )
        enabled = StoreEnabledCurrency(
            store_id=context.store_id,
            currency_code=currency.code,
            status="active",
            enabled_by_user_id=context.principal_user_id,
        )
        price_list = PriceList(
            store_id=context.store_id,
            currency_code=currency.code,
            status="active",
            is_default=True,
            created_by_user_id=context.principal_user_id,
        )
        self._session.add_all([settings, enabled, price_list])
        return StoreCurrencyConfiguration(settings, currency, price_list)

    @staticmethod
    def _escape_like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
