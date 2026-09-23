"""Operator-only cleanup for expired login limiter history."""

import asyncio

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_migration_settings


async def prune() -> int:
    engine = create_async_engine(get_migration_settings().require_migration_database_url())
    try:
        async with engine.begin() as connection:
            result = await connection.execute(
                sa.text("""
                    DELETE FROM admin_login_rate_limits
                    WHERE expires_at < CURRENT_TIMESTAMP - INTERVAL '1 day'
                """)
            )
            return result.rowcount or 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    print(f"Pruned {asyncio.run(prune())} expired login limit rows")
