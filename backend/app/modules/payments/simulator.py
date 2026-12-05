"""Deterministic in-process payment simulator (FR-PAY-001, FR-PAY-002; payments are simulated).

The result is exactly the requested outcome; the reference is derived from the inputs, so
the same attempt always yields the same result. Nothing here talks to a network.
"""

from __future__ import annotations

import hashlib

from app.modules.payments.domain import PaymentOutcome, PaymentResult


class PaymentSimulator:
    def authorize(
        self, amount_cents: int, outcome: PaymentOutcome, *, attempt_key: str = ""
    ) -> PaymentResult:
        if amount_cents < 0:
            raise ValueError("amount_cents must not be negative")
        seed = f"{attempt_key}|{outcome.value}|{amount_cents}"
        digest = hashlib.sha256(seed.encode()).hexdigest()
        return PaymentResult(outcome=outcome, reference=f"SIM-{digest[:12].upper()}")
