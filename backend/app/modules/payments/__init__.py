"""Payments module: deterministic payment simulator and payment records (FR-PAY-001 to 005).

Public interface (ARCHITECTURE 3.3): `PaymentAuthorizer` (the port), `PaymentSimulator`,
`PaymentOutcome`, `PaymentResult` and `PaymentsService`. Calls no other module.
"""

from app.modules.payments.domain import PaymentAuthorizer, PaymentOutcome, PaymentResult
from app.modules.payments.service import PaymentAttempt, PaymentsService
from app.modules.payments.simulator import PaymentSimulator

__all__ = [
    "PaymentAttempt",
    "PaymentAuthorizer",
    "PaymentOutcome",
    "PaymentResult",
    "PaymentSimulator",
    "PaymentsService",
]
