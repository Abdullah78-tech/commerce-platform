import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings, validate_database_url
from app.models.audit_log import AuditLog
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.store import Store
from app.models.store_domain import StoreDomain
from app.models.store_membership import StoreMembership
from app.models.user import User
from app.repositories.store_domain import StoreDomainRepository
from app.security.context import PlatformAccessContext
from app.security.permissions import Permission, StoreRole
from app.security.principal import VerifiedPrincipal
from app.services.admin_pagination import InvalidAdminCursorError
from app.services.authorization import AccessDeniedError, AuthorizationService
from app.services.platform_role import PlatformRoleService
from app.services.store_membership import MembershipChangeError, StoreMembershipService

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
MIGRATION_URL = os.getenv("PHASE2C_MIGRATION_DATABASE_URL", "")
RUNTIME_URL = os.getenv("PHASE2C_RUNTIME_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not MIGRATION_URL and not RUNTIME_URL,
    reason="requires fresh Phase 2C PostgreSQL migration and runtime URLs",
)


async def preflight_disposable_database() -> None:
    if os.getenv("PHASE2C_DISPOSABLE_TEST_OPT_IN") != "yes":
        raise RuntimeError("Explicit Phase 2C disposable-test opt-in is required")
    expected = os.getenv("PHASE2C_EXPECTED_DATABASE", "")
    if not expected.startswith("phase2c_test_") or not expected.removeprefix("phase2c_test_"):
        raise RuntimeError("Expected database must have a unique phase2c_test_ name")
    for url, role in ((MIGRATION_URL, "commerce_migration"), (RUNTIME_URL, "commerce_runtime")):
        validate_database_url("Phase 2C test URL", url, role, False)
    migration = make_url(MIGRATION_URL)
    runtime = make_url(RUNTIME_URL)
    if (
        migration.database != expected
        or runtime.database != expected
        or (migration.host, migration.port or 5432) != (runtime.host, runtime.port or 5432)
    ):
        raise RuntimeError("Both URLs must target the expected disposable database")

    identities: list[tuple[Any, ...]] = []
    for url in (MIGRATION_URL, RUNTIME_URL):
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection, connection.begin():
                await connection.execute(sa.text("SET TRANSACTION READ ONLY"))
                identity = (
                    await connection.execute(
                        sa.text(
                            "SELECT current_database(), current_schema(), "
                            "inet_server_addr()::text, inet_server_port(), "
                            "(SELECT oid FROM pg_database WHERE datname = current_database())"
                        )
                    )
                ).one()
                identities.append(tuple(identity))
                occupied = await connection.scalar(
                    sa.text("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_class c
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE n.nspname <> 'information_schema'
                              AND left(n.nspname, 3) <> 'pg_'
                              AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
                        )
                    """)
                )
                if identity[0] != expected or identity[1] != "public" or occupied:
                    raise RuntimeError("Refusing a non-empty or unexpected database")
        finally:
            await engine.dispose()
    if identities[0] != identities[1]:
        raise RuntimeError("Connected database identities differ")


@pytest.fixture(scope="module", autouse=True)
def migrated_database() -> Iterator[None]:
    asyncio.run(preflight_disposable_database())
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("MIGRATION_DATABASE_URL", MIGRATION_URL)
        environment.setenv("DATABASE_URL", RUNTIME_URL)
        get_settings.cache_clear()
        config = Config(str(BACKEND_DIRECTORY / "alembic.ini"))
        command.upgrade(config, "head")
        try:
            yield
        finally:
            command.downgrade(config, "base")
            get_settings.cache_clear()


async def add_store(session: AsyncSession, slug: str) -> Store:
    store = Store(name=slug.replace("-", " ").title(), slug=slug)
    session.add(store)
    await session.flush()
    return store


async def add_user(session: AsyncSession, email: str) -> User:
    user = User(email=email)
    session.add(user)
    await session.flush()
    return user


def add_membership(
    session: AsyncSession, *, store: Store, user: User, role: StoreRole
) -> StoreMembership:
    membership = StoreMembership(
        store_id=store.id,
        user_id=user.id,
        status="active",
        role=role.value,
    )
    session.add(membership)
    return membership


async def current_owner_user_id(session: AsyncSession, *, store_id: UUID) -> UUID | None:
    return await session.scalar(
        sa.select(StoreMembership.user_id).where(
            StoreMembership.store_id == store_id,
            StoreMembership.role == StoreRole.STORE_OWNER.value,
            StoreMembership.revoked_at.is_(None),
        )
    )


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(RUNTIME_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as database_session:
        yield database_session
    await engine.dispose()


async def test_cross_store_roles_and_scoped_repository(session: AsyncSession) -> None:
    store_a = await add_store(session, "authorization-a")
    store_b = await add_store(session, "authorization-b")
    store_c = await add_store(session, "authorization-c")
    user = await add_user(session, "different-roles@example.com")
    add_membership(session, store=store_a, user=user, role=StoreRole.PRODUCT_MANAGER)
    add_membership(session, store=store_b, user=user, role=StoreRole.VIEWER)
    foreign_domain = StoreDomain(store_id=store_b.id, hostname="foreign.example.com")
    session.add(foreign_domain)
    await session.flush()

    authorization = AuthorizationService(session)
    principal = VerifiedPrincipal(user_id=user.id)
    context_a = await authorization.authorize_store_access(
        principal=principal,
        store_id=store_a.id,
        permission=Permission.PRODUCT_MANAGE,
    )
    assert context_a.role is StoreRole.PRODUCT_MANAGER
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal,
            store_id=store_b.id,
            permission=Permission.PRODUCT_MANAGE,
        )
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal,
            store_id=store_c.id,
            permission=Permission.STORE_READ,
        )
    assert (
        await StoreDomainRepository(session).get_by_id(
            context=context_a, domain_id=foreign_domain.id
        )
        is None
    )

    own_domain = StoreDomainRepository(session).add(
        context=context_a, hostname="derived-store.example.com"
    )
    await session.flush()
    assert own_domain.store_id == store_a.id


async def test_authorized_store_listing_is_membership_scoped_searchable_and_cursor_bound(
    session: AsyncSession,
) -> None:
    user = await add_user(session, "store-browser@example.com")
    other_user = await add_user(session, "other-browser@example.com")
    alpha = await add_store(session, "browser-alpha")
    beta = await add_store(session, "browser-beta")
    foreign = await add_store(session, "browser-foreign")
    add_membership(session, store=alpha, user=user, role=StoreRole.STORE_ADMIN)
    add_membership(session, store=beta, user=user, role=StoreRole.VIEWER)
    add_membership(session, store=foreign, user=other_user, role=StoreRole.STORE_ADMIN)
    await session.flush()

    service = AuthorizationService(session)
    first = await service.authorized_stores(
        principal=VerifiedPrincipal(user_id=user.id), limit=1, search="browser", cursor=None
    )
    assert len(first.items) == 1
    assert first.next_cursor is not None
    second = await service.authorized_stores(
        principal=VerifiedPrincipal(user_id=user.id),
        limit=1,
        search="browser",
        cursor=first.next_cursor,
    )
    assert {first.items[0].id, second.items[0].id} == {alpha.id, beta.id}
    assert foreign.id not in {first.items[0].id, second.items[0].id}
    with pytest.raises(InvalidAdminCursorError):
        await service.authorized_stores(
            principal=VerifiedPrincipal(user_id=other_user.id),
            limit=1,
            search="browser",
            cursor=first.next_cursor,
        )
    platform_user = await add_user(session, "platform-browser@example.com")
    platform_assignment = PlatformRoleAssignment(
        user_id=platform_user.id,
        role="platform_super_admin",
        assigned_by_user_id=platform_user.id,
    )
    session.add(platform_assignment)
    await session.flush()
    platform_page = await service.authorized_stores(
        principal=VerifiedPrincipal(user_id=platform_user.id),
        limit=10,
        search="browser",
        cursor=None,
    )
    assert {item.id for item in platform_page.items} == {alpha.id, beta.id, foreign.id}
    assert all(item.authorization_scope == "platform" for item in platform_page.items)
    assert all(item.role is None for item in platform_page.items)
    platform_assignment.revoked_at = datetime.now(UTC)
    platform_assignment.revoked_by_user_id = platform_user.id
    await session.flush()


async def test_current_state_changes_take_effect_immediately(session: AsyncSession) -> None:
    store = await add_store(session, "current-state")
    user = await add_user(session, "current-state@example.com")
    membership = add_membership(session, store=store, user=user, role=StoreRole.VIEWER)
    await session.flush()
    authorization = AuthorizationService(session)
    principal = VerifiedPrincipal(user_id=user.id)

    await authorization.authorize_store_access(
        principal=principal, store_id=store.id, permission=Permission.STORE_READ
    )
    membership.status = "suspended"
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )

    membership.status = "active"
    user.status = "disabled"
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )
    user.status = "active"
    user.deleted_at = datetime.now(UTC)
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )
    user.deleted_at = None
    store.status = "suspended"
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )
    store.status = "active"
    store.deleted_at = datetime.now(UTC)
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )
    store.deleted_at = None
    membership.status = "revoked"
    membership.revoked_at = datetime.now(UTC)
    membership.revoked_by_user_id = user.id
    await session.flush()
    with pytest.raises(AccessDeniedError):
        await authorization.authorize_store_access(
            principal=principal, store_id=store.id, permission=Permission.STORE_READ
        )


async def test_super_admin_access_without_membership_is_audited(session: AsyncSession) -> None:
    store = await add_store(session, "platform-access")
    user = await add_user(session, "platform-admin@example.com")
    owner = await add_user(session, "platform-transfer-owner@example.com")
    successor = await add_user(session, "platform-transfer-successor@example.com")
    add_membership(session, store=store, user=owner, role=StoreRole.STORE_OWNER)
    add_membership(session, store=store, user=successor, role=StoreRole.STORE_ADMIN)
    session.add(PlatformRoleAssignment(user_id=user.id, role="platform_super_admin"))
    await session.flush()

    context = await AuthorizationService(session).authorize_store_access(
        principal=VerifiedPrincipal(user_id=user.id),
        store_id=store.id,
        permission=Permission.MEMBERSHIP_MANAGE,
    )
    await session.flush()
    assert context.is_platform_super_admin
    assert context.role is None
    event = await session.scalar(
        sa.select(AuditLog).where(AuditLog.action == "authorization.platform_store_access")
    )
    assert event is not None
    assert event.authorization_scope == "platform"
    assert event.store_id == store.id
    assert event.actor_user_id == user.id

    await StoreMembershipService(session).transfer_ownership(
        context=context,
        new_owner_user_id=successor.id,
    )
    assert await current_owner_user_id(session, store_id=store.id) == successor.id
    transfer_event = await session.scalar(
        sa.select(AuditLog).where(
            AuditLog.action == "store_membership.ownership_transferred",
            AuditLog.store_id == store.id,
        )
    )
    assert transfer_event is not None
    assert transfer_event.authorization_scope == "platform"
    assert transfer_event.actor_user_id == user.id


async def test_transfer_rejects_disabled_or_deleted_successor_without_changes(
    session: AsyncSession,
) -> None:
    store = await add_store(session, "ineligible-successor")
    owner = await add_user(session, "ineligible-owner@example.com")
    successor = await add_user(session, "ineligible-successor@example.com")
    add_membership(session, store=store, user=owner, role=StoreRole.STORE_OWNER)
    add_membership(session, store=store, user=successor, role=StoreRole.STORE_ADMIN)
    await session.flush()
    owner_context = await AuthorizationService(session).authorize_store_access(
        principal=VerifiedPrincipal(user_id=owner.id),
        store_id=store.id,
        permission=Permission.OWNERSHIP_TRANSFER,
    )
    memberships = StoreMembershipService(session)

    successor.status = "disabled"
    with pytest.raises(MembershipChangeError, match="active successor"):
        await memberships.transfer_ownership(
            context=owner_context,
            new_owner_user_id=successor.id,
        )
    assert await current_owner_user_id(session, store_id=store.id) == owner.id

    successor.status = "active"
    successor.deleted_at = datetime.now(UTC)
    with pytest.raises(MembershipChangeError, match="active successor"):
        await memberships.transfer_ownership(
            context=owner_context,
            new_owner_user_id=successor.id,
        )
    assert await current_owner_user_id(session, store_id=store.id) == owner.id
    assert (
        await session.scalar(
            sa.select(AuditLog.id).where(
                AuditLog.action == "store_membership.ownership_transferred",
                AuditLog.store_id == store.id,
            )
        )
        is None
    )


async def test_stale_former_owner_context_cannot_win_a_later_transfer(
    session: AsyncSession,
) -> None:
    store = await add_store(session, "serialized-transfer")
    former_owner = await add_user(session, "former-owner@example.com")
    current_owner = await add_user(session, "current-owner@example.com")
    alternate = await add_user(session, "alternate-owner@example.com")
    add_membership(session, store=store, user=former_owner, role=StoreRole.STORE_OWNER)
    add_membership(session, store=store, user=current_owner, role=StoreRole.STORE_ADMIN)
    add_membership(session, store=store, user=alternate, role=StoreRole.STORE_ADMIN)
    await session.flush()
    stale_context = await AuthorizationService(session).authorize_store_access(
        principal=VerifiedPrincipal(user_id=former_owner.id),
        store_id=store.id,
        permission=Permission.OWNERSHIP_TRANSFER,
    )
    memberships = StoreMembershipService(session)
    await memberships.transfer_ownership(
        context=stale_context,
        new_owner_user_id=current_owner.id,
    )

    with pytest.raises(MembershipChangeError, match="no longer the current owner"):
        await memberships.transfer_ownership(
            context=stale_context,
            new_owner_user_id=alternate.id,
        )
    assert await current_owner_user_id(session, store_id=store.id) == current_owner.id
    alternate_role = await session.scalar(
        sa.select(StoreMembership.role).where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == alternate.id,
        )
    )
    assert alternate_role == StoreRole.STORE_ADMIN.value
    assert (
        await session.scalar(
            sa.select(sa.func.count(AuditLog.id)).where(
                AuditLog.action == "store_membership.ownership_transferred",
                AuditLog.store_id == store.id,
            )
        )
        == 1
    )


async def test_role_escalation_is_rejected_and_ownership_is_dedicated(
    session: AsyncSession,
) -> None:
    store = await add_store(session, "role-rules")
    owner = await add_user(session, "owner-rules@example.com")
    admin = await add_user(session, "admin-rules@example.com")
    staff = await add_user(session, "staff-rules@example.com")
    target = await add_user(session, "target-rules@example.com")
    rollback_target = await add_user(session, "rollback-rules@example.com")
    add_membership(session, store=store, user=owner, role=StoreRole.STORE_OWNER)
    add_membership(session, store=store, user=admin, role=StoreRole.STORE_ADMIN)
    add_membership(session, store=store, user=staff, role=StoreRole.PRODUCT_MANAGER)
    add_membership(session, store=store, user=target, role=StoreRole.VIEWER)
    await session.flush()
    authorization = AuthorizationService(session)
    admin_context = await authorization.authorize_store_access(
        principal=VerifiedPrincipal(user_id=admin.id),
        store_id=store.id,
        permission=Permission.MEMBERSHIP_MANAGE,
    )
    staff_context = await authorization.authorize_store_access(
        principal=VerifiedPrincipal(user_id=staff.id),
        store_id=store.id,
        permission=Permission.STORE_READ,
    )
    owner_context = await authorization.authorize_store_access(
        principal=VerifiedPrincipal(user_id=owner.id),
        store_id=store.id,
        permission=Permission.OWNERSHIP_TRANSFER,
    )
    memberships = StoreMembershipService(session)

    with pytest.raises(MembershipChangeError, match="dedicated"):
        await memberships.assign_membership(
            context=admin_context,
            user_id=admin.id,
            role=StoreRole.STORE_OWNER,
        )
    with pytest.raises(PermissionError):
        await memberships.assign_membership(
            context=staff_context,
            user_id=target.id,
            role=StoreRole.VIEWER,
        )
    with pytest.raises(MembershipChangeError, match="dedicated"):
        await memberships.change_role(
            context=admin_context,
            user_id=owner.id,
            role=StoreRole.STORE_ADMIN,
        )
    with pytest.raises(PermissionError, match="Platform authorization"):
        await PlatformRoleService(session).assign_super_admin(
            context=cast(PlatformAccessContext, admin_context), user_id=admin.id
        )

    savepoint = await session.begin_nested()
    rolled_back_membership = await memberships.assign_membership(
        context=admin_context,
        user_id=rollback_target.id,
        role=StoreRole.VIEWER,
    )
    await session.flush()
    rolled_back_id = rolled_back_membership.id
    await savepoint.rollback()
    assert await session.get(StoreMembership, rolled_back_id) is None
    assert (
        await session.scalar(
            sa.select(AuditLog.id).where(
                AuditLog.subject_id == rolled_back_id,
                AuditLog.action == "store_membership.assigned",
            )
        )
        is None
    )

    await memberships.transfer_ownership(
        context=owner_context,
        new_owner_user_id=target.id,
    )
    await session.flush()
    new_owner_role = await session.scalar(
        sa.select(StoreMembership.role).where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == target.id,
        )
    )
    assert new_owner_role == StoreRole.STORE_OWNER.value
    assert await session.scalar(
        sa.select(AuditLog.id).where(AuditLog.action == "store_membership.ownership_transferred")
    )
