from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.store_domain import StoreDomain
from app.security.context import StoreAccessContext


class StoreDomainRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self, *, context: StoreAccessContext, domain_id: UUID
    ) -> StoreDomain | None:
        return await self._session.scalar(
            select(StoreDomain).where(
                StoreDomain.id == domain_id,
                StoreDomain.store_id == context.store_id,
                StoreDomain.deleted_at.is_(None),
            )
        )

    def add(
        self, *, context: StoreAccessContext, hostname: str, is_primary: bool = False
    ) -> StoreDomain:
        domain = StoreDomain(
            store_id=context.store_id,
            hostname=hostname,
            is_primary=is_primary,
        )
        self._session.add(domain)
        return domain
