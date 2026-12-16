"""Catalog errors mapped to problem details by the API layer (ARCHITECTURE 3.8)."""

from __future__ import annotations

from app.core.errors import AppError


class CategoryNotFoundError(AppError):
    status_code = 404
    code = "category_not_found"
    title = "Category not found"


class ProductNotFoundError(AppError):
    """Also raised for draft and archived products: they are not public (FR-CAT-006)."""

    status_code = 404
    code = "product_not_found"
    title = "Product not found"


class InvalidFilterError(AppError):
    """A filter names an attribute outside the category schema or has a bad value."""

    status_code = 422
    code = "invalid_filter"
    title = "Invalid filter"


class InvalidComparisonError(AppError):
    """A comparison needs one to four distinct products (FR-CMP-001)."""

    status_code = 422
    code = "invalid_comparison"
    title = "Invalid comparison"


class MediaNotFoundError(AppError):
    """Unknown or malformed media key; the two are deliberately indistinguishable."""

    status_code = 404
    code = "media_not_found"
    title = "Media not found"
