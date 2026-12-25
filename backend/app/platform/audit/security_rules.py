"""Which security events become audit entries, and what each entry says (FR-PLAT-011).

An entry names accounts by user ID only and holds no email, address, password, code or token.
An account that does not exist is the target `unknown`, never anything derived from what
was typed. Events that are not listed stay in the logs only. These actions are hidden from
`audit.read_own`, which would otherwise show which hidden IDs belong to staff.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.core.security_events import CollectedEvent, Field


@dataclass(frozen=True, slots=True)
class AuditRule:
    action: str
    split_by_role: bool = False  # the writer looks up whether the account is a staff account
    staff_caller: bool = False  # only a back-office caller can raise it
    actor: str | None = None  # the event field with the signed-in caller's user ID
    target_type: str = "user"
    target: str = "user_id"  # the event field with the target
    details: tuple[str, ...] = field(default=())  # event fields copied into `changes`


_SIGN_IN_FAILED = AuditRule("auth.sign_in_failed", split_by_role=True)
_SIGN_IN_LOCKED = AuditRule("auth.sign_in_locked", split_by_role=True, details=("step",))
_MFA_AT_SIGN_IN = AuditRule("auth.mfa_failed", split_by_role=True)  # not signed in: no actor
_MFA_SIGNED_IN = AuditRule("auth.mfa_failed", split_by_role=True, actor="user_id")
_REAUTH = AuditRule(
    "auth.reauthentication_failed", split_by_role=True, actor="user_id", details=("method",)
)
_DENIED = AuditRule(
    "access.denied",
    actor="user_id",
    target_type="route",
    target="route",
    details=("permission", "reason"),
)

RULES: Mapping[str, AuditRule] = {
    "sign_in_failed": _SIGN_IN_FAILED,
    "sign_in_locked": _SIGN_IN_LOCKED,
    "mfa_failed": _MFA_AT_SIGN_IN,
    "mfa_confirm_failed": _MFA_SIGNED_IN,
    "mfa_disable_failed": _MFA_SIGNED_IN,
    "mfa_regenerate_failed": _MFA_SIGNED_IN,
    "reauthentication_failed": _REAUTH,
    "authorization_denied": _DENIED,
    "mfa_enrollment_required": _DENIED,
    "role_change_refused": AuditRule(
        "role.change_refused", staff_caller=True, actor="actor_id", details=("reason",)
    ),
    "customer_change_refused": AuditRule(
        "customer.access_refused", staff_caller=True, actor="actor_id", details=("reason",)
    ),
    "ai_tool_denied": AuditRule(
        "ai.tool_denied",
        target_type="tool",
        target="tool",
        details=("assistant", "reason", "caller_kind"),
    ),
}
UNKNOWN_TARGET = "unknown"
ACTIONS = tuple(sorted({rule.action for rule in RULES.values()}))


def number(event: CollectedEvent, name: str | None) -> int | None:
    value: Field = event.fields.get(name) if name else None
    return value if isinstance(value, int) else None
