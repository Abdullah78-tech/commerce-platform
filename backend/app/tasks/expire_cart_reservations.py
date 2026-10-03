"""Bounded, idempotent cleanup for expired anonymous-cart reservations."""

import argparse
import asyncio

from app.core.config import get_settings
from app.database.session import get_cart_async_session_factory
from app.services.cart import CartService


async def expire_cart_reservations(limit: int) -> tuple[int, int]:
    async with get_cart_async_session_factory().begin() as session:
        result = await CartService(session, get_settings()).cleanup_expired(limit=limit)
        return result.reservations_expired, result.carts_expired


def main() -> None:
    parser = argparse.ArgumentParser(description="Expire bounded stale cart reservations")
    parser.add_argument("--limit", type=int, default=500, choices=range(1, 1001))
    arguments = parser.parse_args()
    reservations, carts = asyncio.run(expire_cart_reservations(arguments.limit))
    print(f"expired_reservations={reservations} expired_carts={carts}")


if __name__ == "__main__":
    main()
