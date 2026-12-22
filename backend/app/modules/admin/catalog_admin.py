"""Catalog administration use cases (SHOP-042): the transaction boundary and the audit entry.

The catalog module changes its tables without committing; here every successful write records
exactly one audit entry in the SAME transaction and then commits. A no-op (empty `changes`)
and every failure record nothing: the transaction is rolled back (or simply never committed).
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.audit_actions import AuditAction
from app.modules.auth.authorization import Actor
from app.modules.catalog import CategoryAdministration, ProductAdministration
from app.modules.catalog.admin_errors import VerifiedFactsError
from app.modules.catalog.admin_views import AdminCategory, AdminProduct, Written
from app.modules.catalog.profile import SYNTHETIC_PROFILE, CatalogProfile
from app.modules.inventory import InventoryService
from app.platform import audit


class CatalogAdministration:
    def __init__(
        self,
        session: AsyncSession,
        image_hosts: Collection[str],
        profile: CatalogProfile = SYNTHETIC_PROFILE,
    ) -> None:
        self._session = session
        self._profile = profile
        self.products = ProductAdministration(session, image_hosts, profile)
        self.categories = CategoryAdministration(session)
        self._inventory = InventoryService(session)

    async def product(self, product_id: int) -> AdminProduct:
        """Detail with the exact stock level, which back-office users may see."""
        view = await self.products.get(product_id)
        return await self._with_stock(view)

    async def _with_stock(self, view: AdminProduct) -> AdminProduct:
        stock = await self._inventory.on_hand_for([view.id])
        return view.model_copy(update={"on_hand": stock.get(view.id, 0)})

    async def _commit[T: (AdminProduct, AdminCategory)](
        self, actor: Actor, action: AuditAction, target_type: str, written: Written[T]
    ) -> T:
        if not written.changes:
            await self._session.rollback()
            return written.view
        await audit.record(
            self._session,
            audit.AuditActor.user(actor.user_id),
            action,
            target_type,
            written.view.id,
            written.changes,
        )
        await self._session.commit()
        return written.view

    async def write_product(
        self, actor: Actor, action: AuditAction, written: Written[AdminProduct]
    ) -> AdminProduct:
        return await self._with_stock(await self._commit(actor, action, "product", written))

    async def write_category(
        self, actor: Actor, action: AuditAction, written: Written[AdminCategory]
    ) -> AdminCategory:
        """Every category write ends here. In a sourced catalog none is allowed: renaming a unit
        or moving a category would change what a verified value says."""
        if self._profile.sources_required:
            await self._session.rollback()
            raise VerifiedFactsError("Categories and attributes of this catalog are fixed.")
        return await self._commit(actor, action, "category", written)
