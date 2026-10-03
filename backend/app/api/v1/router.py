from fastapi import APIRouter

from app.api.v1.routes.admin_stores import router as admin_stores_router
from app.api.v1.routes.attributes import router as attributes_router
from app.api.v1.routes.authentication import router as authentication_router
from app.api.v1.routes.cart import router as cart_router
from app.api.v1.routes.catalog import router as catalog_router
from app.api.v1.routes.currency_settings import router as currency_settings_router
from app.api.v1.routes.health import router as health_router
from app.api.v1.routes.inventory import router as inventory_router
from app.api.v1.routes.media import router as media_router
from app.api.v1.routes.pricing import router as pricing_router
from app.api.v1.routes.promotions import router as promotions_router
from app.api.v1.routes.storefront import router as storefront_router
from app.api.v1.routes.storefront_admin import router as storefront_admin_router
from app.api.v1.routes.variants import router as variants_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(authentication_router)
api_router.include_router(admin_stores_router)
api_router.include_router(attributes_router)
api_router.include_router(inventory_router)
api_router.include_router(media_router)
api_router.include_router(currency_settings_router)
api_router.include_router(catalog_router)
api_router.include_router(cart_router)
api_router.include_router(variants_router)
api_router.include_router(pricing_router)
api_router.include_router(promotions_router)
api_router.include_router(storefront_admin_router)
api_router.include_router(storefront_router)
