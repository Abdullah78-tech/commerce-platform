from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


@lru_cache
def get_async_engine() -> AsyncEngine:
    settings = get_settings()
    return _engine(settings.require_database_url(), settings.environment)


@lru_cache
def get_auth_async_engine() -> AsyncEngine:
    settings = get_settings()
    return _engine(settings.require_auth_database_url(), settings.environment)


@lru_cache
def get_storefront_async_engine() -> AsyncEngine:
    settings = get_settings()
    return _engine(settings.require_storefront_database_url(), settings.environment)


@lru_cache
def get_cart_async_engine() -> AsyncEngine:
    settings = get_settings()
    return _engine(settings.require_cart_database_url(), settings.environment)


@lru_cache
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_async_engine(), expire_on_commit=False)


@lru_cache
def get_auth_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_auth_async_engine(), expire_on_commit=False)


@lru_cache
def get_storefront_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_storefront_async_engine(), expire_on_commit=False)


@lru_cache
def get_cart_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_cart_async_engine(), expire_on_commit=False)


def _engine(url: str, environment: str) -> AsyncEngine:
    if environment == "test":
        return create_async_engine(url, poolclass=NullPool)
    return create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_timeout=5)


async def dispose_session_factories() -> None:
    get_async_session_factory.cache_clear()
    get_auth_async_session_factory.cache_clear()
    get_storefront_async_session_factory.cache_clear()
    get_cart_async_session_factory.cache_clear()
    if get_async_engine.cache_info().currsize:
        await get_async_engine().dispose()
        get_async_engine.cache_clear()
    if get_auth_async_engine.cache_info().currsize:
        await get_auth_async_engine().dispose()
        get_auth_async_engine.cache_clear()
    if get_storefront_async_engine.cache_info().currsize:
        await get_storefront_async_engine().dispose()
        get_storefront_async_engine.cache_clear()
    if get_cart_async_engine.cache_info().currsize:
        await get_cart_async_engine().dispose()
        get_cart_async_engine.cache_clear()


async def get_database_session() -> AsyncIterator[AsyncSession]:
    async with get_async_session_factory().begin() as session:
        yield session


async def get_storefront_database_session() -> AsyncIterator[AsyncSession]:
    """Use only the storefront role in a database-enforced read-only transaction."""
    async with get_storefront_async_session_factory().begin() as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        yield session


async def get_cart_database_session() -> AsyncIterator[AsyncSession]:
    """Use only the narrowly privileged cart application role."""
    async with get_cart_async_session_factory().begin() as session:
        yield session


async def get_auth_database_session() -> AsyncIterator[AsyncSession]:
    async with get_auth_async_session_factory().begin() as session:
        yield session
