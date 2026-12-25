"""Audit logging platform component (SHOP-041; ARCHITECTURE 5, FR-PLAT-011).

Usage from any module's use case, in the same transaction as the change::

    await audit.record(
        session,
        AuditActor.user(actor.user_id),
        "product.update",
        "product",
        product_id,
        {"price_cents": {"before": 100, "after": 120}},
    )
    await session.commit()
"""

from app.platform.audit.redaction import ChangeSet
from app.platform.audit.security_rules import ACTIONS as SECURITY_ACTIONS
from app.platform.audit.service import AuditActor, AuditEvent, AuditFilters, record, search

__all__ = [
    "SECURITY_ACTIONS",
    "AuditActor",
    "AuditEvent",
    "AuditFilters",
    "ChangeSet",
    "record",
    "search",
]
