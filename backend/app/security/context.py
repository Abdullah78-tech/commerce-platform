from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.security.permissions import Permission, StoreRole


@dataclass(frozen=True, slots=True)
class StoreAccessContext:
    store_id: UUID
    principal_user_id: UUID
    role: StoreRole | None
    permissions: frozenset[Permission]
    authorization_scope: Literal["platform", "store"]

    @property
    def is_platform_super_admin(self) -> bool:
        return self.authorization_scope == "platform"

    def allows(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if not self.allows(permission):
            raise PermissionError(f"Permission required: {permission}")


@dataclass(frozen=True, slots=True)
class PlatformAccessContext:
    principal_user_id: UUID
