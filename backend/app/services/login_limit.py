import hashlib
import hmac

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.security.client_address import client_address


def client_hash(address: str, key: str) -> str:
    return hmac.new(key.encode(), f"client:{address}".encode(), hashlib.sha256).hexdigest()


class LoginLimiter:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def check(self, request: Request) -> int | None:
        key = self._settings.require_login_limit_hmac_key()
        address = client_address(request, self._settings)
        hashed_client = client_hash(address, key)
        global_hash = hmac.new(key.encode(), b"global", hashlib.sha256).hexdigest()
        scopes = (
            ("global_1m", global_hash, 60, self._settings.login_global_minute_max),
            ("client_5m", hashed_client, 300, self._settings.login_client_five_minute_max),
            ("client_1h", hashed_client, 3600, self._settings.login_client_hour_max),
        )
        retry_after = 0
        # All workers take locks in this order. Counters commit in a short transaction.
        for scope, key_hash, window_seconds, maximum in scopes:
            row = (
                await self._session.execute(
                    text("""
                        INSERT INTO admin_login_rate_limits AS limits
                            (scope, key_hash, attempt_count, window_started_at,
                             expires_at, updated_at)
                        VALUES (:scope, :key_hash, 1, clock_timestamp(),
                            clock_timestamp() + make_interval(secs => :window_seconds),
                            clock_timestamp())
                        ON CONFLICT (scope, key_hash) DO UPDATE SET
                            attempt_count = CASE WHEN limits.expires_at <= clock_timestamp()
                                THEN 1 ELSE limits.attempt_count + 1 END,
                            window_started_at = CASE WHEN limits.expires_at <= clock_timestamp()
                                THEN clock_timestamp() ELSE limits.window_started_at END,
                            expires_at = CASE WHEN limits.expires_at <= clock_timestamp()
                                THEN clock_timestamp() + make_interval(secs => :window_seconds)
                                ELSE limits.expires_at END,
                            updated_at = clock_timestamp()
                        RETURNING attempt_count,
                            GREATEST(1, CEIL(EXTRACT(EPOCH FROM expires_at -
                                clock_timestamp())))::integer
                    """),
                    {"scope": scope, "key_hash": key_hash, "window_seconds": window_seconds},
                )
            ).one()
            if row.attempt_count > maximum:
                retry_after = max(retry_after, row[1])
        return retry_after or None
