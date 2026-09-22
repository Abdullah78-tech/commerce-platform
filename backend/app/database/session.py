from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


@lru_cache
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    settings = get_settings()
    if settings.environment == "test":
        engine = create_async_engine(
            settings.require_database_url(),
            poolclass=NullPool,
        )
    else:
        engine = create_async_engine(
            settings.require_database_url(),
            pool_pre_ping=True,
        )
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_database_session() -> AsyncIterator[AsyncSession]:
    async with get_async_session_factory().begin() as session:
        yield session
