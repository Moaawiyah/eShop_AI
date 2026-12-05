"""Payments public service: records every simulated attempt (FR-PAY-005). The caller commits."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.domain import PaymentOutcome, PaymentResult
from app.modules.payments.models import SimulatedPayment


class PaymentsService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_attempt(self, order_id: int, amount_cents: int, result: PaymentResult) -> None:
        self._session.add(
            SimulatedPayment(
                order_id=order_id,
                outcome=result.outcome.value,
                amount_cents=amount_cents,
                simulator_reference=result.reference,
            )
        )
        await self._session.flush()

    async def latest_outcomes(self, order_ids: Iterable[int]) -> dict[int, PaymentOutcome]:
        """The outcome of the most recent attempt per order."""
        ids = sorted(set(order_ids))
        if not ids:
            return {}
        rows = await self._session.execute(
            select(SimulatedPayment.order_id, SimulatedPayment.outcome)
            .where(SimulatedPayment.order_id.in_(ids))
            .order_by(SimulatedPayment.id)
        )
        return {order_id: PaymentOutcome(outcome) for order_id, outcome in rows}  # last wins
