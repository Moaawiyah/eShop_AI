"""Dashboard KPIs (FR-ADM-012): composes the orders and inventory public interfaces."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.dashboard_schemas import (
    DashboardPeriod,
    DashboardResponse,
    DayRevenue,
    ExcludedOrders,
    ImportsStatus,
    InventoryAttention,
    UrgentProductResponse,
)
from app.modules.inventory import low_stock_report
from app.modules.orders.domain import OrderStatus
from app.modules.orders.metrics import order_kpis, window_start

PERIOD_DAYS: dict[DashboardPeriod, int | None] = {"7d": 7, "30d": 30, "90d": 90, "all": None}


async def build_dashboard(
    session: AsyncSession, period: DashboardPeriod, now: datetime
) -> DashboardResponse:
    days = PERIOD_DAYS[period]
    kpis = await order_kpis(session, now, days)
    stock = await low_stock_report(session)
    count = kpis.order_count
    return DashboardResponse(
        period=period,
        window_start=window_start(now, days),
        generated_at=now,
        revenue_cents=kpis.revenue_cents,
        order_count=count,
        # Integer division rounds down: the average never overstates revenue.
        average_order_value_cents=kpis.revenue_cents // count if count else 0,
        excluded_orders=ExcludedOrders(
            pending_payment=kpis.excluded[OrderStatus.PENDING_PAYMENT],
            payment_failed=kpis.excluded[OrderStatus.PAYMENT_FAILED],
            cancelled=kpis.excluded[OrderStatus.CANCELLED],
            refunded=kpis.excluded[OrderStatus.REFUNDED],
        ),
        daily=[
            DayRevenue(date=p.day, revenue_cents=p.revenue_cents, order_count=p.order_count)
            for p in kpis.daily
        ],
        inventory=InventoryAttention(
            low_stock_count=stock.low_stock_count,
            out_of_stock_count=stock.out_of_stock_count,
            urgent=[
                UrgentProductResponse(
                    product_id=u.product_id,
                    sku=u.sku,
                    name=u.name,
                    availability=u.availability.value,  # type: ignore[arg-type]
                    on_hand=u.on_hand,
                    low_stock_threshold=u.low_stock_threshold,
                )
                for u in stock.urgent
            ],
        ),
        imports=ImportsStatus(),
    )
