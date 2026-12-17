"""Authorization matrix: every admin route x {customer, each back-office role} (SHOP-049).

Two independent expectations must both hold for every route and role:
* DERIVED from `ROLE_PERMISSIONS` and the route's declared guard (self-consistency);
* a HAND-WRITTEN table of the PRD's intent per route family (catches a wrong
  `ROLE_PERMISSIONS` edit that the derived rule would accept).
Anonymous callers (401) are also covered by `test_admin_matrix.py`.
"""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.permissions import ROLE_PERMISSIONS, Role
from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import running_app
from tests.integration.test_admin_matrix import call, operations

pytestmark = pytest.mark.anyio
A, C, OM = Role.ADMINISTRATOR, Role.CATALOG_MANAGER, Role.ORDER_MANAGER
DO = Role.DEVOPS_OPERATOR
# (path prefix, writes?) -> roles the PRD allows. `writes` is any non-GET method.
PRD_ROUTE_ACCESS: dict[tuple[str, bool], frozenset[Role]] = {
    ("products", False): frozenset({A, C, OM}),
    ("products", True): frozenset({A, C}),
    ("brands", False): frozenset({A, C, OM}),
    ("categories", False): frozenset({A, C, OM}),
    ("categories", True): frozenset({A, C}),
    ("imports", False): frozenset({A, C, DO}),  # PRD 5: DevOps reads (SHOP-082)
    ("imports", True): frozenset({A, C}),
    ("price-sync", False): frozenset({A, C, DO}),  # SHOP-059: the imports permissions
    ("price-sync", True): frozenset({A, C}),
    ("price-history", False): frozenset({A, C, DO}),  # PRD 5: imports and price sync
    ("jobs", False): frozenset({A, DO}),  # PRD 5: DevOps reads, only the administrator writes
    ("jobs", True): frozenset({A}),
    ("inventory", False): frozenset({A, C, OM}),
    ("inventory", True): frozenset({A, C}),
    ("orders", False): frozenset({A, OM}),
    ("orders", True): frozenset({A, OM}),
    ("customers", False): frozenset({A, OM}),
    ("customers", True): frozenset({A}),  # disable and enable
    ("users", False): frozenset({A}),
    ("users", True): frozenset({A}),
    ("audit", False): frozenset({A, C, OM}),  # C and O: own entries only
    ("dashboard", False): frozenset({A, OM}),
    ("analytics", False): frozenset({A, OM}),  # same reporting permission as the dashboard
}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def prd_roles(method: str, url: str) -> frozenset[Role]:
    family = url.removeprefix(f"{ADMIN}/").split("/")[0]
    return PRD_ROUTE_ACCESS[(family, method != "GET")]


@pytest.mark.parametrize("role", [None, *Role], ids=lambda r: "customer" if r is None else r.value)
async def test_every_admin_route_gives_each_role_the_expected_status(
    role: Role | None, database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(
        database_settings, clean_tables, "staff@example.com", role=role.value if role else None
    ) as (app, client, _):
        held = ROLE_PERMISSIONS[role] if role else frozenset()
        checked = 0
        for method, url, accepted in operations(app):
            status = await call(client, method, url)
            derived_allowed = bool(accepted & held)
            prd_allowed = role is not None and role in prd_roles(method, url)
            assert derived_allowed == prd_allowed, (role, method, url)
            if prd_allowed:
                assert status not in (401, 403), (role, method, url, status)
            else:
                assert status == 403, (role, method, url, status)
            checked += 1
        assert checked >= 30


async def test_a_guest_session_gets_401_for_every_route(database_settings: Settings) -> None:
    async with running_app(database_settings) as (app, guest):
        await guest.get("/api/v1/auth/csrf")
        statuses = {await call(guest, m, u) for m, u, _ in operations(app)}
    assert statuses == {401}
