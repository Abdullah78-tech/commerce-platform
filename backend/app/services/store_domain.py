from sqlalchemy.ext.asyncio import AsyncSession

from app.models.store_domain import StoreDomain
from app.repositories.store_domain import StoreDomainRepository
from app.security.context import StoreAccessContext
from app.security.permissions import Permission
from app.services.audit import AuditService


class StoreDomainService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = StoreDomainRepository(session)
        self._audit = AuditService(session)

    async def add_domain(
        self,
        *,
        context: StoreAccessContext,
        hostname: str,
        is_primary: bool = False,
    ) -> StoreDomain:
        context.require(Permission.DOMAIN_MANAGE)
        domain = self._repository.add(
            context=context,
            hostname=hostname,
            is_primary=is_primary,
        )
        await self._session.flush()
        self._audit.record_store_event(
            context=context,
            action="store_domain.created",
            subject_type="store_domain",
            subject_id=domain.id,
        )
        return domain
