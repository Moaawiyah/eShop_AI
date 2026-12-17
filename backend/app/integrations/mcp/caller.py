"""The authenticated caller of a tool. Built by the server from the session, never from model
output; carries no personal data (no user ID, email or session)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum


class CallerKind(StrEnum):
    ANONYMOUS = "anonymous"
    CUSTOMER = "customer"
    STAFF = "staff"
    EXTERNAL_MCP = "external_mcp"  # a local MCP client over stdio (SHOP-073, ADR-0021)


class Scope(IntEnum):
    """Ordered: a caller holding a scope also satisfies every lower requirement."""

    PUBLIC = 1
    CUSTOMER = 2
    STAFF = 3


_CEILING = {
    CallerKind.ANONYMOUS: Scope.PUBLIC,
    CallerKind.CUSTOMER: Scope.CUSTOMER,
    CallerKind.EXTERNAL_MCP: Scope.PUBLIC,
}


@dataclass(frozen=True, slots=True)
class Caller:
    kind: CallerKind
    scopes: frozenset[Scope]

    def __post_init__(self) -> None:
        ceiling = _CEILING.get(self.kind, Scope.STAFF)
        if not self.scopes or max(self.scopes) > ceiling:
            raise ValueError("Scopes exceed what the caller kind may hold.")

    @classmethod
    def anonymous(cls) -> Caller:
        return cls(CallerKind.ANONYMOUS, frozenset({Scope.PUBLIC}))

    @classmethod
    def external_mcp(cls) -> Caller:
        """An external local MCP client: public catalog scope only, never more."""
        return cls(CallerKind.EXTERNAL_MCP, frozenset({Scope.PUBLIC}))

    @classmethod
    def customer(cls) -> Caller:
        return cls(CallerKind.CUSTOMER, frozenset({Scope.PUBLIC, Scope.CUSTOMER}))

    @classmethod
    def staff(cls) -> Caller:
        return cls(CallerKind.STAFF, frozenset(Scope))

    def grants(self, required: Scope) -> bool:
        return max(self.scopes) >= required
