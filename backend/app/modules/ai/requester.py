"""Who is asking, as opaque hashed keys (no personal data reaches limits, budgets or prompts).

* `session_id`: the session hash; conversations are bound to it.
* `budget_key`: keys the Gatekeeper's per-session token budget so that rotating sessions does
  not reset it: the hashed user ID when signed in, else the hashed client IP.
* `client_ip`: the trusted-proxy-aware address for the per-IP rate limit (never logged here).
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
        key = _hash("user", str(user_id)) if user_id is not None else _hash("ip", client_ip)
        return cls(session_id, client_ip, key)
