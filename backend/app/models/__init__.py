"""Import every mapped model so Alembic registers it in Base.metadata."""

from app.models.audit_log import AuditLog
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.store import Store
from app.models.store_domain import StoreDomain
from app.models.store_membership import StoreMembership
from app.models.user import User

__all__ = [
    "AuditLog",
    "PlatformRoleAssignment",
    "Store",
    "StoreDomain",
    "StoreMembership",
    "User",
]
