"""Price sync use cases that write (SHOP-059): approve, reject and run now.

Each writes its change and exactly one audit entry in ONE transaction, then commits. Repeating
a decision that was already made the same way returns it without a second price change, history
row or audit entry (idempotent); the opposite decision is a conflict.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.audit_actions import AuditAction
from app.modules.auth.authorization import Actor
from app.modules.catalog import CatalogPriceSync
from app.modules.imports.price_errors import ApprovalNotFoundError, ApprovalNotPendingError
from app.modules.imports.price_models import PriceChangeApproval
from app.modules.imports.price_sync import JOB_PRICE_SYNC
from app.platform import audit
from app.platform.jobs import JobQueue

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def manual_slot(now: datetime, window_seconds: int) -> datetime:
    window = timedelta(seconds=window_seconds)
    return EPOCH + ((now - EPOCH) // window) * window


class PriceApprovalService:
    def __init__(self, session: AsyncSession, queue: JobQueue, window_seconds: int) -> None:
        self._session = session
        self._queue = queue
        self._window = window_seconds

    async def approve(self, actor: Actor, approval_id: int) -> PriceChangeApproval:
        await self._lock_product(approval_id)  # product before approval, like every price writer
        approval = await self._locked(approval_id)
        if approval.status == "approved":
            await self._session.commit()  # nothing changed: releases the lock
            return approval
        self._require_pending(approval)
        now = datetime.now(UTC)
        await CatalogPriceSync(self._session).apply_price(
            approval.product_id,
            approval.proposed_cents,
            source=approval.source,
            simulated=approval.simulated,
            now=now,
            expected_old=approval.old_cents,
            actor_user_id=actor.user_id,
        )
        await self._decide(actor, approval, "approved", now, AuditAction.PRICE_CHANGE_APPROVED)
        return approval

    async def reject(self, actor: Actor, approval_id: int) -> PriceChangeApproval:
        approval = await self._locked(approval_id)
        if approval.status == "rejected":
            await self._session.commit()
            return approval
        self._require_pending(approval)
        await self._decide(
            actor, approval, "rejected", datetime.now(UTC), AuditAction.PRICE_CHANGE_REJECTED
        )
        return approval

    async def run_now(self, actor: Actor) -> tuple[int, datetime, bool]:
        """Enqueue a sync for the current window: (job ID, slot, newly requested)."""
        slot = manual_slot(datetime.now(UTC), self._window)
        queued = await self._queue.enqueue(
            self._session,
            JOB_PRICE_SYNC,
            {"slot": slot.isoformat(), "trigger": "manual"},
            f"price-sync:manual:{slot.isoformat()}",
            actor_id=actor.user_id,
        )
        if queued.created:
            changes: audit.ChangeSet = {"slot": {"before": None, "after": slot.isoformat()}}
            await self._audit(
                actor, AuditAction.PRICE_SYNC_REQUESTED, "job", queued.job.id, changes
            )
        await self._session.commit()
        return queued.job.id, slot, queued.created

    async def _lock_product(self, approval_id: int) -> None:
        product_id = await self._session.scalar(
            select(PriceChangeApproval.product_id).where(PriceChangeApproval.id == approval_id)
        )
        if product_id is not None:
            await CatalogPriceSync(self._session).lock(product_id)

    async def _locked(self, approval_id: int) -> PriceChangeApproval:
        row = (
            await self._session.scalars(
                select(PriceChangeApproval)
                .where(PriceChangeApproval.id == approval_id)
                .with_for_update()
            )
        ).first()
        if row is None:
            raise ApprovalNotFoundError
        return row

    @staticmethod
    def _require_pending(approval: PriceChangeApproval) -> None:
        if approval.status != "pending":
            raise ApprovalNotPendingError(approval.status)

    async def _decide(
        self,
        actor: Actor,
        approval: PriceChangeApproval,
        status: str,
        now: datetime,
        action: AuditAction,
    ) -> None:
        approval.status, approval.decided_by, approval.decided_at = status, actor.user_id, now
        changes: audit.ChangeSet = {
            "status": {"before": "pending", "after": status},
            "price_cents": {"before": approval.old_cents, "after": approval.proposed_cents},
        }
        await self._audit(actor, action, "price_change_approval", approval.id, changes)
        await self._session.commit()

    async def _audit(
        self,
        actor: Actor,
        action: AuditAction,
        target: str,
        target_id: int,
        changes: audit.ChangeSet,
    ) -> None:
        await audit.record(
            self._session, audit.AuditActor.user(actor.user_id), action, target, target_id, changes
        )
