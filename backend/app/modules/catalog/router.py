"""Public catalog endpoints (ARCHITECTURE 8): thin handlers over `CatalogService`."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query

from app.database.session import SessionDep
from app.modules.catalog.dependencies import ProfileDep
from app.modules.catalog.listing import ProductListing
from app.modules.catalog.params import ProductListParams, SearchParams
from app.modules.catalog.schemas import (
    CategoryDetailResponse,
    CategoryTreeResponse,
    ProductDetailResponse,
    ProductListResponse,
)
from app.modules.catalog.service import CatalogService
from app.platform.rate_limit_http import SearchRateLimit

SLUG = r"^[a-z0-9]+(-[a-z0-9]+)*$"
SlugPath = Annotated[str, Path(max_length=80, pattern=SLUG)]
NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not found (problem details)."},
    422: {"description": "Invalid parameters (problem details)."},
}

FILTER_HELP = (
    "Attribute filters for the selected `category`: `attr.<key>=<value>` (repeat to"
    " combine values with OR) and, for numeric attributes, `attr.<key>.min` and"
    " `attr.<key>.max`. Keys come from the category's facets. Unknown parameters"
    " return 422."
)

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
    summary="Paginated active products with filters and facets",
    description=FILTER_HELP,
    response_model=ProductListResponse,
    responses=NOT_FOUND,
)
async def list_products(
    params: Annotated[ProductListParams, Query()],
    session: SessionDep,
    profile: ProfileDep,
    _: SearchRateLimit,
) -> ProductListResponse:
    return await ProductListing(session, profile=profile).run(params)


@router.get(
    "/search",
    operation_id="catalog_search_products",
    summary="Keyword search with typo tolerance, filters and facets",
    description=FILTER_HELP,
    response_model=ProductListResponse,
    responses=NOT_FOUND,
)
async def search_products(
    params: Annotated[SearchParams, Query()],
    session: SessionDep,
    profile: ProfileDep,
    _: SearchRateLimit,
) -> ProductListResponse:
    return await ProductListing(session, profile=profile).run(params)


@router.get(
    "/products/{slug}",
    operation_id="catalog_get_product",
    summary="Active product details",
    response_model=ProductDetailResponse,
    responses=NOT_FOUND,
)
async def get_product(slug: SlugPath, session: SessionDep) -> ProductDetailResponse:
    return await CatalogService(session).product(slug)
