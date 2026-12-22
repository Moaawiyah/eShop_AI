"""Back-office catalog errors mapped to problem details (ARCHITECTURE 3.8). Messages are
safe for administrators and never echo raw input."""

from __future__ import annotations

from app.core.errors import AppError


class InvalidCatalogDataError(AppError):
    status_code = 422
    code = "invalid_catalog_data"
    title = "Invalid catalog data"


class StaleRecordError(AppError):
    status_code = 409
    code = "stale_record"
    title = "Record changed"

    def __init__(self) -> None:
        super().__init__("The record was changed by someone else. Reload it and retry.")


class ConflictError(AppError):
    """Base for 409 conflicts that carry their own code."""

    status_code = 409


class SlugTakenError(ConflictError):
    code = "slug_taken"
    title = "Slug already in use"


class SkuTakenError(ConflictError):
    code = "sku_taken"
    title = "SKU already in use"


class InvalidStatusTransitionError(ConflictError):
    code = "invalid_status_transition"
    title = "Status change not allowed"


class ActivationBlockedError(ConflictError):
    code = "activation_blocked"
    title = "Product cannot be activated"


class VerifiedFactsError(ConflictError):
    """The `realworld` catalog: facts carry a recorded source, so only the operator's verified
    import (`app.realworld import`) may write them, and the categories and units that give them
    their meaning are fixed (FR-IMP-026). Simulated prices, stock, slug and status stay editable."""

    code = "verified_facts_read_only"
    title = "Product facts change only through a verified import"


class CategoryCycleError(ConflictError):
    code = "category_cycle"
    title = "Invalid category move"


class CategoryDepthError(ConflictError):
    code = "category_depth_exceeded"
    title = "Category tree too deep"


class CategoryArchivedError(ConflictError):
    code = "category_archived"
    title = "Category is archived"


class CategoryHasActiveProductsError(ConflictError):
    code = "category_has_active_products"
    title = "Category has active products"


class CategoryHasActiveChildrenError(ConflictError):
    code = "category_has_active_children"
    title = "Category has active subcategories"


class AttributeInUseError(ConflictError):
    code = "attribute_in_use"
    title = "Attribute is in use"


class SchemaConflictError(ConflictError):
    code = "schema_conflict"
    title = "Attribute schema conflict"
