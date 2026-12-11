"""Audit actions and the registry of admin write routes (SHOP-041, AC-020, FR-ADM-010).

Every non-GET route under `/api/v1/admin` MUST be listed in `ADMIN_WRITE_AUDIT_ACTIONS` with the
action its handler records; `tests/api/test_admin_guards.py` fails the build for an
unmapped write route (and for a stale entry). Later tasks (catalog, inventory, orders and
customers admin) extend `AuditAction` and the registry together with their routes.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

ADMIN_PREFIX = "/api/v1/admin"
ROLE_PATH = f"{ADMIN_PREFIX}/users/{{user_id}}/roles/{{role}}"


class AuditAction(StrEnum):
    ROLE_GRANT = "role.grant"
    ROLE_REVOKE = "role.revoke"
    USER_CREATE_ADMIN = "user.create_admin"  # recorded by the `create-admin` command


# (HTTP method, declared path) -> the action recorded by a successful call.
ADMIN_WRITE_AUDIT_ACTIONS: Mapping[tuple[str, str], AuditAction] = {
    ("PUT", ROLE_PATH): AuditAction.ROLE_GRANT,
    ("DELETE", ROLE_PATH): AuditAction.ROLE_REVOKE,
}
