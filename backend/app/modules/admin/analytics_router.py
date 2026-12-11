"""`GET /api/v1/admin/analytics` (FR-ADM-013); read-only, so no audit entry."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.analytics import build_analytics, pick_granularity, resolve_window
from app.modules.admin.analytics_schemas import (
    AnalyticsPreset,
    AnalyticsResponse,
    GranularityChoice,
)
from app.modules.auth.authorization import Actor, require_permission

router = APIRouter()
AnalyticsReader = Annotated[Actor, require_permission(Permission.DASHBOARD_READ)]


@router.get(
    "/analytics",
    operation_id="admin_analytics",
    summary="Sales trends, top products and category performance (permission `dashboard.read`)",
    response_model=AnalyticsResponse,
    responses={
        401: {"description": "Not signed in (problem details)."},
        403: {"description": "Missing permission (problem details)."},
        422: {"description": "Invalid range or parameter (problem details)."},
    },
)
async def analytics(
    _: AnalyticsReader,
    session: SessionDep,
    period: Annotated[
        AnalyticsPreset | None, Query(description="Preset ending today; default `30d`.")
    ] = None,
    start: Annotated[
        date | None, Query(alias="from", description="Custom first UTC day (with `to`).")
    ] = None,
    end: Annotated[date | None, Query(alias="to", description="Custom last UTC day.")] = None,
    granularity: Annotated[GranularityChoice, Query()] = "auto",
    top: Annotated[int, Query(ge=1, le=20, description="Rows per top-products list.")] = 10,
    compare: Annotated[bool, Query(description="Add the previous equal-length period.")] = False,
) -> AnalyticsResponse:
    now = datetime.now(UTC)
    window = resolve_window(period, start, end, now.date())
    return await build_analytics(
        session,
        window,
        pick_granularity(granularity, window.days),
        top=top,
        compare=compare,
        now=now,
    )
