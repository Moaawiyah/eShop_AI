"""Category write use cases (SHOP-042, FR-ADM-005). Never commit (the admin use case audits
and commits). All structure changes serialize on one advisory lock, so cycles and depth
violations cannot slip in through concurrent moves.

Rules: slugs are unique across the tree; depth is at most 3 (database CHECK as well); a
category cannot move under itself or a descendant; a category with active products or
non-archived subcategories cannot be archived; nothing can be created or moved under, or
restored below, an archived category. Categories are never deleted.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import admin_category_views as views
from app.modules.catalog.admin_attributes import replace_attributes
from app.modules.catalog.admin_errors import (
    CategoryArchivedError,
    CategoryCycleError,
    CategoryDepthError,
    CategoryHasActiveChildrenError,
    CategoryHasActiveProductsError,
    SlugTakenError,
)
from app.modules.catalog.admin_repository import NOW, AdminCatalogRepository
from app.modules.catalog.admin_schemas import (
    AttributesReplace,
    CategoryCreate,
    CategoryMove,
    CategoryUpdate,
    CategoryVersion,
)
from app.modules.catalog.admin_support import change, ensure_fresh, invalid_data, load_tree
from app.modules.catalog.admin_views import AdminCategory, AdminCategoryTree, Written
from app.modules.catalog.domain import ProductStatus, validate_slug
from app.modules.catalog.errors import CategoryNotFoundError
from app.modules.catalog.models import Category

MAX_DEPTH = 3  # matches the `depth_range` CHECK constraint


class CategoryAdministration:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AdminCatalogRepository(session)

    async def tree(self) -> AdminCategoryTree:
        return await views.category_tree(self._repository)

    async def _view(self, category_id: int) -> AdminCategory:
        return (await views.category_nodes(self._repository))[category_id]

    async def _locked(self, category_id: int, version: Any = None) -> Category:
        await self._repository.lock_categories()
        row = await self._repository.category(category_id, lock="update")
        if row is None:
            raise CategoryNotFoundError
        if version is not None:
            ensure_fresh(row.updated_at, version)
        return row

    async def _parent(self, parent_id: int | None) -> Category | None:
        if parent_id is None:
            return None
        parent = await self._repository.category(parent_id, lock="share")
        if parent is None:
            raise CategoryNotFoundError
        if parent.archived_at is not None:
            raise CategoryArchivedError("The parent category is archived.")
        return parent

    async def _check_slug(self, slug: str, ignore: int) -> None:
        with invalid_data():
            validate_slug(slug)
        if await self._repository.slug_taken(Category, slug, ignore=ignore):
            raise SlugTakenError("A category with this slug exists.")

    async def create(self, payload: CategoryCreate) -> Written[AdminCategory]:
        await self._repository.lock_categories()
        parent = await self._parent(payload.parent_id)
        depth = parent.depth + 1 if parent else 0
        if depth > MAX_DEPTH:
            raise CategoryDepthError(f"Categories can be nested at most {MAX_DEPTH + 1} levels.")
        await self._check_slug(payload.slug, ignore=0)
        tree = await load_tree(self._repository)
        position = len(tree.children(payload.parent_id))
        row = Category(
            slug=payload.slug,
            name=payload.name,
            parent_id=payload.parent_id,
            depth=depth,
            sort_order=position,
        )
        try:
            self._session.add(row)
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            raise SlugTakenError("A category with this slug exists.") from None
        changes = {
            "slug": change(None, row.slug),
            "name": change(None, row.name),
            "parent_id": change(None, row.parent_id),
            "sort_order": change(None, position),
        }
        return Written(await self._view(row.id), changes)

    async def update(self, category_id: int, payload: CategoryUpdate) -> Written[AdminCategory]:
        row = await self._locked(category_id, payload.updated_at)
        changes: dict[str, dict[str, Any]] = {}
        values: dict[str, str] = {}
        if payload.name is not None and payload.name != row.name:
            changes["name"], values["name"] = change(row.name, payload.name), payload.name
        if payload.slug is not None and payload.slug != row.slug:
            await self._check_slug(payload.slug, ignore=row.id)
            changes["slug"], values["slug"] = change(row.slug, payload.slug), payload.slug
        if changes:
            await self._repository.touch_category(row.id, **values)
        return Written(await self._view(row.id), changes)

    async def move(self, category_id: int, payload: CategoryMove) -> Written[AdminCategory]:
        row = await self._locked(category_id, payload.updated_at)
        parent = await self._parent(payload.parent_id)
        tree = await load_tree(self._repository)
        subtree = tree.subtree_ids(row.id)
        if payload.parent_id in subtree:
            raise CategoryCycleError("A category cannot move under itself or its descendants.")
        depth = parent.depth + 1 if parent else 0
        depths = {i: len(tree.path(i)) - 1 for i in subtree}
        height = max(depths.values()) - row.depth
        if depth + height > MAX_DEPTH:
            raise CategoryDepthError(f"Categories can be nested at most {MAX_DEPTH + 1} levels.")
        siblings = [c.id for c in tree.children(payload.parent_id) if c.id != row.id]
        siblings.insert(min(payload.position, len(siblings)), row.id)
        before: dict[str, int | None] = {
            "parent_id": row.parent_id,
            "sort_order": row.sort_order,
            "depth": row.depth,
        }
        old_depth = row.depth
        for index, sibling_id in enumerate(siblings):
            if sibling_id != row.id and tree.by_id[sibling_id].sort_order != index:
                await self._repository.set_columns(sibling_id, sort_order=index)
        after = {
            "parent_id": payload.parent_id,
            "sort_order": siblings.index(row.id),
            "depth": depth,
        }
        changes = {k: change(before[k], after[k]) for k in before if before[k] != after[k]}
        if changes:
            await self._repository.touch_category(row.id, **after)
            for descendant in subtree[1:]:
                await self._repository.set_columns(
                    descendant, depth=depths[descendant] + depth - old_depth
                )
        return Written(await self._view(row.id), changes)

    async def archive(self, category_id: int, payload: CategoryVersion) -> Written[AdminCategory]:
        row = await self._locked(category_id, payload.updated_at)
        if row.archived_at is not None:
            return Written(await self._view(row.id), {})
        tree = await load_tree(self._repository)
        archived = {c.id for c in await self._repository.categories() if c.archived_at}
        if any(c.id not in archived for c in tree.children(row.id)):
            raise CategoryHasActiveChildrenError("Archive the subcategories first.")
        if await self._repository.count_products([row.id], ProductStatus.ACTIVE):
            raise CategoryHasActiveProductsError("Archive or move its active products first.")
        await self._repository.touch_category(row.id, archived_at=NOW)
        return Written(await self._view(row.id), {"archived": change(False, True)})

    async def restore(self, category_id: int, payload: CategoryVersion) -> Written[AdminCategory]:
        row = await self._locked(category_id, payload.updated_at)
        if row.archived_at is None:
            return Written(await self._view(row.id), {})
        await self._parent(row.parent_id)
        await self._repository.touch_category(row.id, archived_at=None)
        return Written(await self._view(row.id), {"archived": change(True, False)})

    async def replace_attributes(
        self, category_id: int, payload: AttributesReplace
    ) -> Written[AdminCategory]:
        row = await self._locked(category_id, payload.updated_at)
        changes = await replace_attributes(self._repository, row, payload.attributes)
        if changes:
            await self._repository.touch_category(row.id)
        return Written(await self._view(row.id), changes)
