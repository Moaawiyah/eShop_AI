"""Back-office roles and permissions (SHOP-040, PRD section 5, NFR-SEC-005).

Roles are stored in `user_roles`; permissions are code-level and derived from roles through
the static `ROLE_PERMISSIONS` mapping, so a role change needs no data migration. Customers are
not a stored role: every registered user without a back-office role is a customer and holds no
back-office permission. Guard routes with `require_permission` (`app.modules.auth.authorization`),
never by checking a role name.

To add a role: add the `Role` member, its `ROLE_PERMISSIONS` entry and a migration that extends
the `ck_user_roles_known_role` constraint (SHOP-049 did this for the three roles below). Least
privilege: a role gets only what its duties need; the rationale per role is in SECURITY.md 7.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum


class Role(StrEnum):
    """Back-office roles (the stored values; keep in sync with the migration's CHECK)."""

    ADMINISTRATOR = "administrator"
    CATALOG_MANAGER = "catalog_manager"
    ORDER_MANAGER = "order_manager"
    DEVOPS_OPERATOR = "devops_operator"


class Permission(StrEnum):
    CATALOG_READ = "catalog.read"
    CATALOG_WRITE = "catalog.write"
    INVENTORY_READ = "inventory.read"
    INVENTORY_WRITE = "inventory.write"
    ORDERS_READ = "orders.read"
    ORDERS_WRITE = "orders.write"
    CUSTOMERS_READ = "customers.read"
    CUSTOMERS_WRITE = "customers.write"
    AUDIT_READ = "audit.read"
    AUDIT_READ_OWN = "audit.read_own"  # the holder's own audit entries only (server-enforced)
    ROLES_MANAGE = "roles.manage"
    DASHBOARD_READ = "dashboard.read"
    IMPORTS_READ = "imports.read"  # import history, errors and price history (SHOP-055)
    IMPORTS_WRITE = "imports.write"  # upload, confirm and retry product imports
    JOBS_READ = "jobs.read"  # job history, dead-letter queue and attempt details (SHOP-056)
    JOBS_WRITE = "jobs.write"  # retry and discard jobs
    OPS_READ = "ops.read"  # operational dashboards (M7); no route uses it yet
    OPS_AI = "ops.ai"  # the DevOps AI assistant (M8); no route uses it yet


# A plain dict on purpose: tests may swap entries to exercise partial roles.
ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.ADMINISTRATOR: frozenset(Permission),
    Role.CATALOG_MANAGER: frozenset(
        {
            Permission.CATALOG_READ,
            Permission.CATALOG_WRITE,
            Permission.INVENTORY_READ,
            Permission.INVENTORY_WRITE,
            Permission.IMPORTS_READ,
            Permission.IMPORTS_WRITE,
            Permission.AUDIT_READ_OWN,
        }
    ),
    Role.ORDER_MANAGER: frozenset(
        {
            Permission.ORDERS_READ,
            Permission.ORDERS_WRITE,
            Permission.CUSTOMERS_READ,
            Permission.CATALOG_READ,
            Permission.INVENTORY_READ,
            Permission.DASHBOARD_READ,
            Permission.AUDIT_READ_OWN,
        }
    ),
    # No audit access until M7: audit entries hold customer emails and customer changes.
    # PRD section 5: DevOps reads job state and import history (R, SHOP-082); only the
    # administrator changes them (W: retry, discard, upload, confirm, approve, run now).
    Role.DEVOPS_OPERATOR: frozenset(
        {Permission.OPS_READ, Permission.OPS_AI, Permission.JOBS_READ, Permission.IMPORTS_READ}
    ),
}


def permissions_for(roles: Iterable[Role]) -> frozenset[Permission]:
    """The union of the permissions of `roles` (empty for a customer)."""
    granted: set[Permission] = set()
    for role in roles:
        granted |= ROLE_PERMISSIONS.get(role, frozenset())
    return frozenset(granted)


def parse_role(value: str) -> Role | None:
    """The role named `value`, or None when it is not a back-office role."""
    try:
        return Role(value)
    except ValueError:
        return None
