from enum import StrEnum
from types import MappingProxyType
from typing import Final


class StoreRole(StrEnum):
    STORE_OWNER = "store_owner"
    STORE_ADMIN = "store_admin"
    PRODUCT_MANAGER = "product_manager"
    ORDER_MANAGER = "order_manager"
    INVENTORY_MANAGER = "inventory_manager"
    VIEWER = "viewer"


class Permission(StrEnum):
    STORE_READ = "store:read"
    STORE_UPDATE = "store:update"
    DOMAIN_READ = "domain:read"
    DOMAIN_MANAGE = "domain:manage"
    MEMBERSHIP_READ = "membership:read"
    MEMBERSHIP_MANAGE = "membership:manage"
    OWNERSHIP_TRANSFER = "ownership:transfer"
    PRODUCT_READ = "product:read"
    PRODUCT_MANAGE = "product:manage"
    ORDER_READ = "order:read"
    ORDER_MANAGE = "order:manage"
    INVENTORY_READ = "inventory:read"
    INVENTORY_MANAGE = "inventory:manage"
    STORE_SETTINGS_READ = "store_settings:read"
    STORE_SETTINGS_MANAGE = "store_settings:manage"
    PROMOTIONS_READ = "promotions:read"
    PROMOTIONS_MANAGE = "promotions:manage"
    STOREFRONT_MANAGE = "storefront:manage"


VIEW_PERMISSIONS: Final = frozenset(
    {
        Permission.STORE_READ,
        Permission.DOMAIN_READ,
        Permission.PRODUCT_READ,
        Permission.ORDER_READ,
        Permission.INVENTORY_READ,
        Permission.STORE_SETTINGS_READ,
        Permission.PROMOTIONS_READ,
    }
)

_ROLE_PERMISSIONS = {
    StoreRole.STORE_OWNER: frozenset(Permission),
    StoreRole.STORE_ADMIN: VIEW_PERMISSIONS
    | {
        Permission.STORE_UPDATE,
        Permission.DOMAIN_MANAGE,
        Permission.MEMBERSHIP_READ,
        Permission.MEMBERSHIP_MANAGE,
        Permission.PRODUCT_MANAGE,
        Permission.ORDER_MANAGE,
        Permission.INVENTORY_MANAGE,
        Permission.STORE_SETTINGS_MANAGE,
        Permission.PROMOTIONS_MANAGE,
        Permission.STOREFRONT_MANAGE,
    },
    StoreRole.PRODUCT_MANAGER: VIEW_PERMISSIONS
    | {Permission.PRODUCT_MANAGE, Permission.PROMOTIONS_MANAGE},
    StoreRole.ORDER_MANAGER: VIEW_PERMISSIONS | {Permission.ORDER_MANAGE},
    StoreRole.INVENTORY_MANAGER: VIEW_PERMISSIONS | {Permission.INVENTORY_MANAGE},
    StoreRole.VIEWER: VIEW_PERMISSIONS,
}

ROLE_PERMISSIONS: Final = MappingProxyType(_ROLE_PERMISSIONS)


def permissions_for_role(role: StoreRole) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]
