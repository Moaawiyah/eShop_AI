"""Read-only price sync queries (SHOP-059): latest runs and approvals."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.lookup import CatalogLookup
from app.modules.imports.presenters import pagination
from app.modules.imports.price_models import PriceChangeApproval, PriceSyncRun
from app.modules.imports.price_schemas import (
    PriceApprovalListResponse,
    PriceApprovalResponse,
    PriceSyncRunResponse,
)


def run_response(run: PriceSyncRun) -> PriceSyncRunResponse:
    return PriceSyncRunResponse(
        id=run.id,
        slot_start=run.slot_start,
        trigger=run.trigger,  # type: ignore[arg-type]
        source=run.source,
        simulated=run.simulated,
        threshold_percent=run.threshold_percent,
        examined=run.examined_count,
        applied=run.applied_count,
        held=run.held_count,
        unchanged=run.unchanged_count,
        created_at=run.created_at,
    )


def approval_response(
    row: PriceChangeApproval, sku: str | None, name: str | None
) -> PriceApprovalResponse:
    return PriceApprovalResponse(
        id=row.id,
        run_id=row.run_id,
        product_id=row.product_id,
        product_sku=sku,
        product_name=name,
        old_cents=row.old_cents,
        proposed_cents=row.proposed_cents,
        change_pct=float(row.change_pct),
        source=row.source,
        simulated=row.simulated,
        status=row.status,  # type: ignore[arg-type]
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        created_at=row.created_at,
    )


class PriceSyncReader:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def latest_runs(self, limit: int) -> list[PriceSyncRun]:
        rows = await self._session.scalars(
            select(PriceSyncRun).order_by(PriceSyncRun.id.desc()).limit(limit)
        )
        return list(rows)

    async def pending_count(self) -> int:
        return int(
            await self._session.scalar(
                select(func.count()).where(PriceChangeApproval.status == "pending")
            )
            or 0
        )

    async def approvals(
        self, status: str | None, product_id: int | None, page: int, page_size: int
    ) -> PriceApprovalListResponse:
        query = select(PriceChangeApproval)
        if status:
            query = query.where(PriceChangeApproval.status == status)
        if product_id:
            query = query.where(PriceChangeApproval.product_id == product_id)
        total = await self._session.scalar(select(func.count()).select_from(query.subquery()))
        rows = list(
            await self._session.scalars(
                query.order_by(PriceChangeApproval.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        return PriceApprovalListResponse(
            items=await self.present(rows), pagination=pagination(page, page_size, total or 0)
        )

    async def present(self, rows: list[PriceChangeApproval]) -> list[PriceApprovalResponse]:
        products = await CatalogLookup(self._session).by_ids(r.product_id for r in rows)
        return [
            approval_response(
                r,
                products[r.product_id].sku if r.product_id in products else None,
                products[r.product_id].name if r.product_id in products else None,
            )
            for r in rows
        ]
