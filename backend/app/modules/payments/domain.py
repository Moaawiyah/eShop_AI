"""Payment simulation types (FR-PAY-001 to 003). No card, CVV or bank data exists anywhere."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class PaymentOutcome(StrEnum):
    """The simulated result a customer picks at checkout."""

    APPROVED = "approved"
    DECLINED = "declined"
    PROCESSING_ERROR = "processing_error"


@dataclass(frozen=True, slots=True)
class PaymentResult:
    outcome: PaymentOutcome
    reference: str  # opaque simulator reference, e.g. "SIM-3F9A1C2B7D40"

    @property
    def approved(self) -> bool:
        return self.outcome is PaymentOutcome.APPROVED


class PaymentAuthorizer(Protocol):
    """The payment port: tests and the checkout use case depend on this, not on the simulator."""

    def authorize(
        self, amount_cents: int, outcome: PaymentOutcome, *, attempt_key: str = ""
    ) -> PaymentResult: ...
