"""Back-office product and category endpoints (SHOP-042, FR-ADM-003/004/005/014).

Reads need `catalog.read`, writes `catalog.write`; every write is listed in
`audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`. Updates carry the `updated_at` of the record as last
read; a stale value gives 409 `stale_record`. Products are archived, never deleted.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, status

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.audit_actions import AuditAction
from app.modules.admin.catalog_admin import CatalogAdministration
from app.modules.auth.authorization import Actor, require_permission
from app.modules.catalog.admin_schemas import (
    AttributesReplace,
    CategoryCreate,
    CategoryMove,
    CategoryUpdate,
    CategoryVersion,
    ProductCreate,
    ProductStatusChange,
    ProductUpdate,
)
from app.modules.catalog.admin_views import (
    AdminBrand,
    AdminCategory,
    AdminCategoryTree,
    AdminProduct,
    AdminProductList,
)
from app.modules.catalog.dependencies import ProfileDep

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown product or category (problem details)."},
    409: {"description": "Stale `updated_at` or a business-rule conflict (problem details)."},
    422: {"description": "Invalid request or catalog data (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.CATALOG_READ)]
Writer = Annotated[Actor, require_permission(Permission.CATALOG_WRITE)]
Id = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
product_router = APIRouter(prefix="/products", tags=["admin-catalog"])
category_router = APIRouter(prefix="/categories", tags=["admin-catalog"])
brand_router = APIRouter(prefix="/brands", tags=["admin-catalog"])


def get_catalog_admin(
    request: Request, session: SessionDep, profile: ProfileDep
) -> CatalogAdministration:
    return CatalogAdministration(session, request.app.state.settings.catalog_image_hosts, profile)


Service = Annotated[CatalogAdministration, Depends(get_catalog_admin)]


def problems(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: PROBLEMS[code] for code in codes}


@brand_router.get(
    "",
    operation_id="admin_brands_list",
    response_model=list[AdminBrand],
    summary="Brands for filters (permission `catalog.read`)",
    responses=problems(401, 403),
)
async def list_brands(_: Reader, service: Service) -> list[AdminBrand]:
    return await service.products.brands()


@product_router.get(
    "",
    operation_id="admin_products_list",
    response_model=AdminProductList,
    summary="Search and filter products of every status (`catalog.read`)",
    responses=problems(401, 403, 422),
)
async def list_products(
    _: Reader,
    service: Service,
    q: Annotated[str | None, Query(max_length=100)] = None,
    product_status: Annotated[
        Literal["draft", "active", "archived"] | None, Query(alias="status")
    ] = None,
    category_id: Annotated[int | None, Query(ge=1, le=9_223_372_036_854_775_807)] = None,
    brand: Annotated[str | None, Query(max_length=80, pattern=r"^[a-z0-9-]+$")] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AdminProductList:
    return await service.products.search(
        q=q,
        status=product_status,
        category_id=category_id,
        brand=brand,
        page=page,
        page_size=page_size,
    )


@product_router.get(
    "/{product_id}",
    operation_id="admin_products_get",
    response_model=AdminProduct,
    summary="Product detail with exact stock (`catalog.read`)",
    responses=problems(401, 403, 404, 422),
)
async def get_product(_: Reader, product_id: Id, service: Service) -> AdminProduct:
    return await service.product(product_id)


@product_router.post(
    "",
    operation_id="admin_products_create",
    response_model=AdminProduct,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft product (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def create_product(actor: Writer, payload: ProductCreate, service: Service) -> AdminProduct:
    written = await service.products.create(payload)
    return await service.write_product(actor, AuditAction.PRODUCT_CREATE, written)


@product_router.patch(
    "/{product_id}",
    operation_id="admin_products_update",
    response_model=AdminProduct,
    summary="Edit a product; needs the current `updated_at` (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def update_product(
    actor: Writer, product_id: Id, payload: ProductUpdate, service: Service
) -> AdminProduct:
    written = await service.products.update(product_id, payload, actor_user_id=actor.user_id)
    return await service.write_product(actor, AuditAction.PRODUCT_UPDATE, written)


@product_router.post(
    "/{product_id}/status",
    operation_id="admin_products_change_status",
    response_model=AdminProduct,
    summary="Publish, archive or restore a product (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def change_status(
    actor: Writer, product_id: Id, payload: ProductStatusChange, service: Service
) -> AdminProduct:
    written = await service.products.change_status(product_id, payload)
    return await service.write_product(actor, AuditAction.PRODUCT_STATUS_CHANGE, written)


@category_router.get(
    "",
    operation_id="admin_categories_list",
    response_model=AdminCategoryTree,
    summary="Category tree with archived nodes and attributes (`catalog.read`)",
    responses=problems(401, 403),
)
async def list_categories(_: Reader, service: Service) -> AdminCategoryTree:
    return await service.categories.tree()


@category_router.post(
    "",
    operation_id="admin_categories_create",
    response_model=AdminCategory,
    status_code=status.HTTP_201_CREATED,
    summary="Create a category, last among its siblings (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def create_category(
    actor: Writer, payload: CategoryCreate, service: Service
) -> AdminCategory:
    written = await service.categories.create(payload)
    return await service.write_category(actor, AuditAction.CATEGORY_CREATE, written)


@category_router.patch(
    "/{category_id}",
    operation_id="admin_categories_update",
    response_model=AdminCategory,
    summary="Rename a category or change its slug (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def update_category(
    actor: Writer, category_id: Id, payload: CategoryUpdate, service: Service
) -> AdminCategory:
    written = await service.categories.update(category_id, payload)
    return await service.write_category(actor, AuditAction.CATEGORY_UPDATE, written)


@category_router.post(
    "/{category_id}/move",
    operation_id="admin_categories_move",
    response_model=AdminCategory,
    summary="Reorder among siblings or move under another parent (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def move_category(
    actor: Writer, category_id: Id, payload: CategoryMove, service: Service
) -> AdminCategory:
    written = await service.categories.move(category_id, payload)
    return await service.write_category(actor, AuditAction.CATEGORY_MOVE, written)


@category_router.post(
    "/{category_id}/archive",
    operation_id="admin_categories_archive",
    response_model=AdminCategory,
    summary="Archive a category without active products (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def archive_category(
    actor: Writer, category_id: Id, payload: CategoryVersion, service: Service
) -> AdminCategory:
    written = await service.categories.archive(category_id, payload)
    return await service.write_category(actor, AuditAction.CATEGORY_ARCHIVE, written)


@category_router.post(
    "/{category_id}/restore",
    operation_id="admin_categories_restore",
    response_model=AdminCategory,
    summary="Restore an archived category (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def restore_category(
    actor: Writer, category_id: Id, payload: CategoryVersion, service: Service
) -> AdminCategory:
    written = await service.categories.restore(category_id, payload)
    return await service.write_category(actor, AuditAction.CATEGORY_RESTORE, written)


@category_router.put(
    "/{category_id}/attributes",
    operation_id="admin_categories_set_attributes",
    response_model=AdminCategory,
    summary="Replace the category's own attribute schema (`catalog.write`)",
    responses=problems(401, 403, 404, 409, 422),
)
async def set_attributes(
    actor: Writer, category_id: Id, payload: AttributesReplace, service: Service
) -> AdminCategory:
    written = await service.categories.replace_attributes(category_id, payload)
    return await service.write_category(actor, AuditAction.CATEGORY_ATTRIBUTES_UPDATE, written)
