import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.admin_credential import AdminCredential
from app.models.admin_login_throttle import AdminLoginThrottle
from app.models.admin_session import AdminSession
from app.models.audit_log import AuditLog
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.user import User
from app.repositories.authentication import AuthenticationRepository
from app.security.passwords import (
    MAXIMUM_PASSWORD_LENGTH,
    hash_password,
    password_hash_needs_rehash,
    verify_password,
)
from app.security.principal import VerifiedPrincipal

SESSION_COOKIE_NAME = "commerce_admin_session"
CSRF_COOKIE_NAME = "commerce_admin_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
STATE_CHANGING_METHODS = frozenset({"DELETE", "PATCH", "POST", "PUT"})


class AuthenticationError(Exception):
    pass


class InvalidCredentialsError(AuthenticationError):
    pass


class LoginRateLimitedError(AuthenticationError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Login is temporarily rate limited")
        self.retry_after_seconds = retry_after_seconds


class InvalidSessionError(AuthenticationError):
    pass


class CsrfValidationError(AuthenticationError):
    pass


class BootstrapNotAllowedError(AuthenticationError):
    pass


@dataclass(frozen=True, slots=True)
class CreatedAdminSession:
    token: str
    csrf_token: str
    expires_at: datetime
    user_id: UUID


def normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if (
        not normalized
        or len(normalized) > 320
        or normalized.count("@") != 1
        or normalized.startswith("@")
        or normalized.endswith("@")
    ):
        raise ValueError("A valid administrator email address is required")
    return normalized


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class AuthenticationService:
    def __init__(self, session: AsyncSession, settings: Settings | None) -> None:
        self._session = session
        self._settings = settings
        self._repository = AuthenticationRepository(session)

    async def bootstrap_initial_super_admin(self, *, email: str, password: str) -> UUID:
        await self._session.execute(sa.text("SELECT pg_advisory_xact_lock(721903040201)"))
        if await self._repository.has_any_super_admin_assignment():
            raise BootstrapNotAllowedError("The initial platform super-admin was already created")
        normalized_email = normalize_email(email)
        user = User(email=normalized_email, status="active")
        self._session.add(user)
        await self._session.flush()
        self._session.add(AdminCredential(user_id=user.id, password_hash=hash_password(password)))
        self._session.add(PlatformRoleAssignment(user_id=user.id, role="platform_super_admin"))
        await self._record_audit(
            authorization_scope="system",
            actor_user_id=None,
            action="authentication.initial_super_admin_created",
            subject_type="user",
            subject_id=user.id,
        )
        return user.id

    async def login(self, *, email: str, password: str) -> CreatedAdminSession:
        settings = self._require_settings()
        try:
            normalized_email = normalize_email(email)
        except ValueError:
            normalized_email = email.strip().lower()[:320]
        identifier_hash = hash_secret(normalized_email)
        await self._repository.lock_login_identifier(identifier_hash)
        now: datetime | None = await self._session.scalar(sa.select(sa.func.clock_timestamp()))
        if now is None:
            raise RuntimeError("Database clock is unavailable")
        throttle = await self._repository.get_throttle(identifier_hash)
        if throttle is not None and throttle.blocked_until is not None:
            if throttle.blocked_until > now:
                retry_after = max(1, int((throttle.blocked_until - now).total_seconds()))
                raise LoginRateLimitedError(retry_after)

        account = await self._repository.get_login_account(normalized_email)
        user, credential = account if account is not None else (None, None)
        password_within_bounds = 0 < len(password) <= MAXIMUM_PASSWORD_LENGTH
        password_valid = (
            verify_password(
                password if password_within_bounds else "invalid-login-password",
                credential.password_hash if credential is not None else None,
            )
            and password_within_bounds
        )
        account_active = user is not None and user.status == "active" and user.deleted_at is None
        if not password_valid or not account_active:
            blocked_until = self._record_failed_attempt(throttle, identifier_hash, now, settings)
            await self._record_login_failure(
                user.id if user is not None else None,
                "authentication.login_failed",
            )
            if blocked_until is not None:
                await self._record_login_failure(None, "authentication.login_rate_limited")
                raise LoginRateLimitedError(max(1, int((blocked_until - now).total_seconds())))
            raise InvalidCredentialsError

        if credential is None or user is None:
            raise InvalidCredentialsError
        self._reset_throttle(throttle, identifier_hash, now)
        if password_hash_needs_rehash(credential.password_hash):
            credential.password_hash = hash_password(password)
            credential.password_changed_at = now

        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        expires_at = now + timedelta(minutes=settings.admin_session_ttl_minutes)
        admin_session = AdminSession(
            user_id=user.id,
            token_hash=hash_secret(token),
            csrf_token_hash=hash_secret(csrf_token),
            created_at=now,
            expires_at=expires_at,
            last_seen_at=now,
        )
        self._session.add(admin_session)
        await self._session.flush()
        await self._record_audit(
            authorization_scope="platform",
            actor_user_id=user.id,
            action="authentication.login_succeeded",
            subject_type="admin_session",
            subject_id=admin_session.id,
        )
        return CreatedAdminSession(token, csrf_token, expires_at, user.id)

    async def resolve_principal(
        self,
        *,
        token: str,
        request_method: str,
        csrf_cookie: str | None,
        csrf_header: str | None,
    ) -> VerifiedPrincipal:
        now = datetime.now(UTC)
        admin_session = await self._repository.get_session(hash_secret(token))
        if admin_session is None or admin_session.revoked_at is not None:
            raise InvalidSessionError
        if admin_session.expires_at <= now:
            admin_session.revoked_at = now
            raise InvalidSessionError
        user = await self._repository.get_user(admin_session.user_id)
        if user is None or user.status != "active" or user.deleted_at is not None:
            admin_session.revoked_at = now
            raise InvalidSessionError
        if request_method in STATE_CHANGING_METHODS:
            if csrf_cookie is None or csrf_header is None:
                raise CsrfValidationError
            cookie_hash = hash_secret(csrf_cookie)
            header_hash = hash_secret(csrf_header)
            if not (
                compare_digest(cookie_hash, header_hash)
                and compare_digest(cookie_hash, admin_session.csrf_token_hash)
            ):
                raise CsrfValidationError
        admin_session.last_seen_at = now
        return VerifiedPrincipal(user_id=user.id)

    async def logout(self, *, token: str, principal: VerifiedPrincipal) -> None:
        now = datetime.now(UTC)
        admin_session = await self._repository.get_session(hash_secret(token))
        if (
            admin_session is None
            or admin_session.revoked_at is not None
            or admin_session.user_id != principal.user_id
        ):
            raise InvalidSessionError
        admin_session.revoked_at = now
        await self._record_audit(
            authorization_scope="platform",
            actor_user_id=principal.user_id,
            action="authentication.logout",
            subject_type="admin_session",
            subject_id=admin_session.id,
        )

    def _record_failed_attempt(
        self,
        throttle: AdminLoginThrottle | None,
        identifier_hash: str,
        now: datetime,
        settings: Settings,
    ) -> datetime | None:
        window = timedelta(minutes=settings.admin_login_window_minutes)
        if throttle is None:
            throttle = AdminLoginThrottle(
                identifier_hash=identifier_hash,
                failure_count=0,
                window_started_at=now,
                updated_at=now,
            )
            self._session.add(throttle)
        elif now - throttle.window_started_at >= window:
            throttle.failure_count = 0
            throttle.window_started_at = now
            throttle.blocked_until = None
        throttle.failure_count += 1
        throttle.updated_at = now
        if throttle.failure_count >= settings.admin_login_max_failures:
            throttle.blocked_until = now + timedelta(minutes=settings.admin_login_block_minutes)
        return throttle.blocked_until

    def _require_settings(self) -> Settings:
        if self._settings is None:
            raise RuntimeError("Authentication settings are required for login")
        return self._settings

    def _reset_throttle(
        self,
        throttle: AdminLoginThrottle | None,
        identifier_hash: str,
        now: datetime,
    ) -> None:
        if throttle is None:
            throttle = AdminLoginThrottle(
                identifier_hash=identifier_hash,
                failure_count=0,
                window_started_at=now,
                updated_at=now,
            )
            self._session.add(throttle)
            return
        throttle.failure_count = 0
        throttle.window_started_at = now
        throttle.blocked_until = None
        throttle.updated_at = now

    async def _record_login_failure(self, subject_id: UUID | None, action: str) -> None:
        await self._record_audit(
            authorization_scope="system",
            actor_user_id=None,
            action=action,
            subject_type="authentication",
            subject_id=subject_id,
        )

    async def _record_audit(
        self,
        *,
        authorization_scope: str,
        actor_user_id: UUID | None,
        action: str,
        subject_type: str,
        subject_id: UUID | None,
    ) -> None:
        await self._session.execute(
            sa.insert(AuditLog)
            .inline()
            .values(
                authorization_scope=authorization_scope,
                store_id=None,
                actor_user_id=actor_user_id,
                action=action,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        )
