"""Import every mapped model so Alembic registers it in Base.metadata."""

from app.models.admin_credential import AdminCredential
from app.models.admin_login_throttle import AdminLoginThrottle
from app.models.admin_session import AdminSession
from app.models.audit_log import AuditLog
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.store import Store
from app.models.store_domain import StoreDomain
from app.models.store_membership import StoreMembership
from app.models.user import User

__all__ = [
    "AdminCredential",
    "AdminLoginThrottle",
    "AdminSession",
    "AuditLog",
    "PlatformRoleAssignment",
    "Store",
    "StoreDomain",
    "StoreMembership",
    "User",
]
