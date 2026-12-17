"""The role x permission table (SHOP-049) against a hand-written copy of the PRD's intent.

A wrong edit of `ROLE_PERMISSIONS` fails here even when the code stays self-consistent.
"""

from __future__ import annotations

import pytest

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, permissions_for

P = Permission
PRD_INTENT: dict[Role, frozenset[str]] = {
    Role.ADMINISTRATOR: frozenset(p.value for p in Permission),
    Role.CATALOG_MANAGER: frozenset(
        {
            "catalog.read",
            "catalog.write",
            "inventory.read",
            "inventory.write",
            "imports.read",  # PRD section 5: Catalog Manager writes imports (SHOP-055)
            "imports.write",
            "audit.read_own",
        }
    ),
    Role.ORDER_MANAGER: frozenset(
        {
            "orders.read",
            "orders.write",
            "customers.read",
            "catalog.read",
            "inventory.read",
            "dashboard.read",
            "audit.read_own",
        }
    ),
    Role.DEVOPS_OPERATOR: frozenset(
        {"ops.read", "ops.ai", "jobs.read", "imports.read"}  # PRD 5: R only (SHOP-082)
    ),
}


def test_every_role_has_exactly_the_documented_permissions() -> None:
    assert set(ROLE_PERMISSIONS) == set(Role) == set(PRD_INTENT)
    for role, expected in PRD_INTENT.items():
        assert {p.value for p in ROLE_PERMISSIONS[role]} == expected, role


@pytest.mark.parametrize("role", [r for r in Role if r is not Role.ADMINISTRATOR])
def test_only_the_administrator_holds_the_sensitive_permissions(role: Role) -> None:
    held = ROLE_PERMISSIONS[role]
    assert not {P.ROLES_MANAGE, P.CUSTOMERS_WRITE, P.AUDIT_READ} & held


def test_devops_gets_no_customer_order_catalog_dashboard_or_audit_access() -> None:
    assert ROLE_PERMISSIONS[Role.DEVOPS_OPERATOR] == {
        P.OPS_READ,
        P.OPS_AI,
        P.JOBS_READ,
        P.IMPORTS_READ,
    }


def test_only_the_administrator_can_change_jobs() -> None:
    writers = {role for role, held in ROLE_PERMISSIONS.items() if P.JOBS_WRITE in held}
    assert writers == {Role.ADMINISTRATOR}


def test_devops_holds_no_write_permission_of_any_kind() -> None:
    assert not {p for p in ROLE_PERMISSIONS[Role.DEVOPS_OPERATOR] if p.value.endswith("write")}


def test_only_administrator_and_catalog_manager_can_change_imports() -> None:
    writers = {role for role, held in ROLE_PERMISSIONS.items() if P.IMPORTS_WRITE in held}
    assert writers == {Role.ADMINISTRATOR, Role.CATALOG_MANAGER}


def test_multiple_roles_give_the_union() -> None:
    both = permissions_for([Role.CATALOG_MANAGER, Role.ORDER_MANAGER])
    assert both == ROLE_PERMISSIONS[Role.CATALOG_MANAGER] | ROLE_PERMISSIONS[Role.ORDER_MANAGER]
    assert P.CATALOG_WRITE in both
    assert P.ORDERS_WRITE in both
    assert P.CUSTOMERS_WRITE not in both
