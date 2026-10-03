"""Import every mapped model so Alembic registers it in Base.metadata."""

from app.models.admin_credential import AdminCredential
from app.models.admin_login_rate_limit import AdminLoginRateLimit
from app.models.admin_login_throttle import AdminLoginThrottle
from app.models.admin_session import AdminSession
from app.models.attributes import (
    AttributeChoice,
    AttributeDefinition,
    CategoryAttributeAssignment,
    ProductAttributeValue,
    ProductDescription,
)
from app.models.audit_log import AuditLog
from app.models.cart import Cart, CartEvent, CartIdempotencyRecord, CartItem, InventoryReservation
from app.models.category import Category
from app.models.collection import Collection
from app.models.currency import Currency
from app.models.inventory import (
    InventoryLevel,
    InventoryLocation,
    InventoryMovement,
    InventoryOperation,
)
from app.models.media import MediaAsset, ProductMediaAssignment, VariantMediaAssignment
from app.models.platform_role_assignment import PlatformRoleAssignment
from app.models.price_list import PriceList
from app.models.product import Product
from app.models.product_category_assignment import ProductCategoryAssignment
from app.models.product_collection_assignment import ProductCollectionAssignment
from app.models.product_option import ProductOption
from app.models.product_option_value import ProductOptionValue
from app.models.product_variant import ProductVariant
from app.models.product_variant_price import ProductVariantPrice
from app.models.product_variant_value import ProductVariantValue
from app.models.promotion import Promotion, PromotionScopeAssignment
from app.models.selling_unit import SellingUnit
from app.models.store import Store
from app.models.store_currency_settings import StoreCurrencySettings
from app.models.store_domain import StoreDomain
from app.models.store_enabled_currency import StoreEnabledCurrency
from app.models.store_membership import StoreMembership
from app.models.storefront_configuration import (
    StorefrontConfiguration,
    StorefrontConfigurationRevision,
    StorefrontRevisionReference,
)
from app.models.user import User

__all__ = [
    "AdminCredential",
    "AdminLoginThrottle",
    "AdminLoginRateLimit",
    "AdminSession",
    "AuditLog",
    "Cart",
    "CartEvent",
    "CartIdempotencyRecord",
    "CartItem",
    "AttributeChoice",
    "AttributeDefinition",
    "CategoryAttributeAssignment",
    "ProductAttributeValue",
    "ProductDescription",
    "Category",
    "Collection",
    "Currency",
    "InventoryLevel",
    "InventoryLocation",
    "InventoryMovement",
    "InventoryOperation",
    "InventoryReservation",
    "MediaAsset",
    "ProductMediaAssignment",
    "VariantMediaAssignment",
    "PlatformRoleAssignment",
    "PriceList",
    "Promotion",
    "PromotionScopeAssignment",
    "Product",
    "ProductCategoryAssignment",
    "ProductCollectionAssignment",
    "ProductOption",
    "ProductOptionValue",
    "ProductVariant",
    "ProductVariantPrice",
    "ProductVariantValue",
    "SellingUnit",
    "Store",
    "StorefrontConfiguration",
    "StorefrontConfigurationRevision",
    "StorefrontRevisionReference",
    "StoreCurrencySettings",
    "StoreDomain",
    "StoreEnabledCurrency",
    "StoreMembership",
    "User",
]
