"""Price history under `/api/v1/admin/price-history` (SHOP-056, FR-IMP-010, AW-04, AC-025).

Read-only, permission `imports.read` (PRD section 5: imports and price sync). Reads through the
public catalog interface `PriceHistoryReader`. Mounted by `app.api.router`.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from math import ceil
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.audit_actions import ADMIN_PREFIX
from app.modules.admin.params import utc_range
from app.modules.auth.authorization import Actor, require_permission
from app.modules.catalog import PriceHistoryFilters, PriceHistoryReader
from app.modules.imports.price_history_schemas import (
    PriceChangeResponse,
    PriceHistoryListResponse,
    PriceHistoryPagination,
)

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.IMPORTS_READ)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix=f"{ADMIN_PREFIX.removeprefix('/api/v1')}/price-history",
    tags=["admin-price-history"],
    dependencies=[Depends(_no_store)],
)


@router.get(
    "",
    operation_id="admin_price_history_list",
    response_model=PriceHistoryListResponse,
    summary="Price changes, newest first, with old and new price in cents (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_price_history(
    _: Reader,
    session: SessionDep,
    product_id: Annotated[int | None, Query(ge=1, le=9_223_372_036_854_775_807)] = None,
    source: Annotated[str | None, Query(max_length=60, pattern=r"^[a-z0-9_.:-]+$")] = None,
    simulated: Annotated[bool | None, Query(description="Only simulated, or only real.")] = None,
    changed_from: Annotated[
        datetime | None, Query(alias="from", description="Inclusive, UTC (naive = UTC).")
    ] = None,
    changed_to: Annotated[
        datetime | None, Query(alias="to", description="Exclusive, UTC (naive = UTC).")
    ] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PriceHistoryListResponse:
    start, end = utc_range(changed_from, changed_to)
    filters = PriceHistoryFilters(product_id, source, simulated, start, end)
    found = await PriceHistoryReader(session).page(
        filters, limit=page_size, offset=(page - 1) * page_size
    )
    return PriceHistoryListResponse(
        items=[PriceChangeResponse.model_validate(asdict(change)) for change in found.items],
        pagination=PriceHistoryPagination(
            page=page,
            page_size=page_size,
            total_items=found.total,
            total_pages=ceil(found.total / page_size),
        ),
    )
