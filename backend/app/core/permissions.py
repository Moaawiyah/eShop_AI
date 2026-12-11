"""Back-office roles and permissions (SHOP-040, PRD section 5, NFR-SEC-005).

Roles are stored in `user_roles`; permissions are code-level and derived from roles through
the static `ROLE_PERMISSIONS` mapping, so a role change needs no data migration. Customers are
not a stored role: every registered user without a back-office role is a customer and holds no
back-office permission. Guard routes with `require_permission` (`app.modules.auth.authorization`),
never by checking a role name.

SHOP-049 adds Catalog Manager, Order Manager and DevOps Operator: add the `Role` member, its
`ROLE_PERMISSIONS` entry and a migration that extends the `ck_user_roles_known_role` constraint.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum


class Role(StrEnum):
    """Back-office roles (the stored values; keep in sync with the migration's CHECK)."""

    ADMINISTRATOR = "administrator"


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
    ROLES_MANAGE = "roles.manage"
    DASHBOARD_READ = "dashboard.read"


# A plain dict on purpose: tests may swap entries to exercise partial roles.
ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.ADMINISTRATOR: frozenset(Permission),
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
