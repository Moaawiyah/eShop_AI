"""Who is asking, as opaque hashed keys (no personal data reaches limits, budgets or prompts).

* `session_id`: the session hash; conversations are bound to it.
* `budget_key`: keys the Gatekeeper's per-session token budget by the real session: the hashed
  user ID when signed in (so signing in elsewhere shares one budget), else the hashed session
  ID. Guests behind one address therefore never share a budget.
* `client_ip`: the trusted-proxy-aware address for the per-IP request limit. Rotating guest
  sessions to reset a session budget is bounded by that limit (120 requests per hour by default)
  times the bounded cost of a turn, and by the global daily token budget.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


def _hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class Requester:
    session_id: str
    client_ip: str
    budget_key: str

    @classmethod
    def of(cls, session_id: str, client_ip: str, user_id: int | None) -> Requester:
        key = _hash("user", str(user_id)) if user_id is not None else _hash("session", session_id)
        return cls(session_id, client_ip, key)
