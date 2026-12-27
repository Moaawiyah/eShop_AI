"""Versioned API router assembly.

Module routers are included here as they are implemented. Health
endpoints are unversioned (ARCHITECTURE section 8) and exposed separately.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI

from app.api.config import router as config_router
from app.api.health import router as health_router
from app.api.profile import router as profile_router
from app.modules.admin.inventory_router import router as admin_inventory_router
from app.modules.admin.router import router as admin_router
from app.modules.ai.router import router as assistant_router
from app.modules.auth.csrf import verify_csrf
from app.modules.auth.router import router as auth_router
from app.modules.cart.router import router as cart_router
from app.modules.cart.wishlist_router import router as wishlist_router
from app.modules.catalog.media import router as media_router
from app.modules.catalog.router import router as catalog_router
from app.modules.imports.jobs_router import router as jobs_router
from app.modules.imports.price_history_router import router as price_history_router
from app.modules.imports.price_sync_router import router as price_sync_router
from app.modules.imports.review_router import router as import_review_router
from app.modules.imports.router import router as imports_router
from app.modules.notifications.router import router as notifications_router
from app.modules.orders.router import router as orders_router

API_PREFIX = "/api/v1"

# CSRF synchronizer token on every unsafe method under /api/v1 (SHOP-032).
api_router = APIRouter(prefix=API_PREFIX, dependencies=[Depends(verify_csrf)])
api_router.include_router(config_router)
api_router.include_router(auth_router)
api_router.include_router(catalog_router)
api_router.include_router(media_router)
api_router.include_router(cart_router)
api_router.include_router(wishlist_router)
api_router.include_router(orders_router)
api_router.include_router(profile_router)
api_router.include_router(notifications_router)
api_router.include_router(admin_router)
api_router.include_router(admin_inventory_router)
api_router.include_router(imports_router)
api_router.include_router(import_review_router)
api_router.include_router(price_sync_router)
api_router.include_router(jobs_router)
api_router.include_router(price_history_router)
api_router.include_router(assistant_router)


def unversioned_routers() -> list[APIRouter]:
    """Routers mounted without the API version prefix."""
    return [health_router]


def prepare_routes(app: FastAPI) -> None:
    """Make the application answer its first request as fast as any other.

    FastAPI prepares the routes of an included router when a request first reaches that router.
    For this application that is 60 ms of work in one piece (several times that with little CPU),
    in which nothing else is answered, and the first request is usually a readiness probe.
    Matching a path that no route has does the same work at start-up."""
    nowhere = {"type": "http", "method": "GET", "path": "/-", "root_path": "", "headers": []}
    for route in app.routes:
        route.matches(nowhere)
