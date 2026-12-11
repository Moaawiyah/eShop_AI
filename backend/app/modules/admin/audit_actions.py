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
INVENTORY_ADJUST_PATH = f"{ADMIN_PREFIX}/inventory/{{product_id}}/adjustments"
INVENTORY_THRESHOLD_PATH = f"{ADMIN_PREFIX}/inventory/{{product_id}}/low-stock-threshold"


class AuditAction(StrEnum):
    ROLE_GRANT = "role.grant"
    ROLE_REVOKE = "role.revoke"
    INVENTORY_ADJUST = "inventory.adjust"
    INVENTORY_THRESHOLD_UPDATE = "inventory.threshold_update"
    USER_CREATE_ADMIN = "user.create_admin"  # recorded by the `create-admin` command


# (HTTP method, declared path) -> the action recorded by a successful call.
ADMIN_WRITE_AUDIT_ACTIONS: Mapping[tuple[str, str], AuditAction] = {
    ("PUT", ROLE_PATH): AuditAction.ROLE_GRANT,
    ("DELETE", ROLE_PATH): AuditAction.ROLE_REVOKE,
    ("POST", INVENTORY_ADJUST_PATH): AuditAction.INVENTORY_ADJUST,
    ("PUT", INVENTORY_THRESHOLD_PATH): AuditAction.INVENTORY_THRESHOLD_UPDATE,
}
