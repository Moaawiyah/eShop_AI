"""Public catalog endpoints (ARCHITECTURE 8): thin handlers over `CatalogService`."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query

from app.database.session import SessionDep
from app.modules.catalog.params import ProductListParams
from app.modules.catalog.schemas import (
    CategoryDetailResponse,
    CategoryTreeResponse,
    ProductDetailResponse,
    ProductListResponse,
)
from app.modules.catalog.service import CatalogService

SLUG = r"^[a-z0-9]+(-[a-z0-9]+)*$"
SlugPath = Annotated[str, Path(max_length=80, pattern=SLUG)]
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not found (problem details)."},
    422: {"description": "Invalid parameters (problem details)."},
}

router = APIRouter(tags=["catalog"])


@router.get(
    "/categories",
    operation_id="catalog_list_categories",
    summary="Category tree",
    response_model=CategoryTreeResponse,
)
async def list_categories(session: SessionDep) -> CategoryTreeResponse:
    return await CatalogService(session).category_tree()


@router.get(
    "/categories/{slug}",
    operation_id="catalog_get_category",
    summary="Category with breadcrumb, subcategories and attribute schema",
    response_model=CategoryDetailResponse,
    responses=NOT_FOUND,
)
async def get_category(slug: SlugPath, session: SessionDep) -> CategoryDetailResponse:
    return await CatalogService(session).category(slug)


@router.get(
    "/products",
    operation_id="catalog_list_products",
    summary="Paginated active products",
    response_model=ProductListResponse,
    responses=NOT_FOUND,
)
async def list_products(
    params: Annotated[ProductListParams, Query()], session: SessionDep
) -> ProductListResponse:
    return await CatalogService(session).list_products(params)


@router.get(
    "/products/{slug}",
    operation_id="catalog_get_product",
    summary="Active product details",
    response_model=ProductDetailResponse,
    responses=NOT_FOUND,
)
async def get_product(slug: SlugPath, session: SessionDep) -> ProductDetailResponse:
    return await CatalogService(session).product(slug)
