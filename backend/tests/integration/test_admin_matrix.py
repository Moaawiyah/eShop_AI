"""Authorization matrix and AC-019 sweep for every admin route (SHOP-040).

Routes are discovered from the application, so a new admin route is covered automatically:
anonymous 401, customer 403, a staff role lacking the route's permission 403, administrator
allowed (never 401 or 403).
"""

from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine

from app.core import permissions
from app.core.permissions import Permission, Role
from app.core.settings import Settings
from tests.api.test_admin_guards import admin_routes, required_guard
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import CsrfClient, running_app

pytestmark = pytest.mark.anyio
PARAMS = {"user_id": "999999", "role": "administrator"}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def operations(app: FastAPI) -> list[tuple[str, str, frozenset[Permission]]]:
    found = []
    for route in admin_routes(app):
        guard = required_guard(route.dependant)
        assert guard is not None
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            url = re.sub(r"\{(\w+)\}", lambda m: PARAMS.get(m.group(1), "1"), route.path)
            found.append((method, url, guard.accepted))
    assert len(found) >= 5  # the discovery itself works
    return found


async def call(client: CsrfClient, method: str, url: str) -> int:
    return (await client.request(method, url, params={"email": "nobody@example.com"})).status_code


async def test_anonymous_and_guest_sessions_get_401(database_settings: Settings) -> None:
    async with running_app(database_settings) as (app, guest):
        await guest.get("/api/v1/auth/csrf")  # a guest session, so CSRF passes
        for method, url, _ in operations(app):
            response = await guest.request(method, url)
            assert response.status_code == 401, (method, url)
            assert response.json()["code"] == "not_authenticated"
    async with running_app(database_settings) as (app, anonymous):
        anonymous.auto_csrf = False
        for method, url, _ in operations(app):
            if method == "GET":
                assert (await anonymous.get(url)).status_code == 401, url


async def test_a_customer_gets_403_on_every_admin_route(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """AC-019: the automated sweep of all routes under /api/v1/admin."""
    async with signed_in(database_settings, clean_tables, "ada@example.com", role=None) as (
        app,
        customer,
        _,
    ):
        for method, url, _permission in operations(app):
            response = await customer.request(method, url)
            assert response.status_code == 403, (method, url)
            assert response.json()["code"] == "permission_denied"


async def test_a_customer_missing_csrf_is_refused_on_writes(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, "ada@example.com", role=None) as (
        app,
        customer,
        _,
    ):
        customer.auto_csrf = False
        for method, url, _permission in operations(app):
            if method != "GET":
                response = await customer.request(method, url)
                assert response.status_code == 403
                assert response.json()["code"] == "csrf_failed"


async def test_an_administrator_is_authorized_on_every_admin_route(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, _):
        for method, url, _permission in operations(app):
            status = await call(admin, method, url)
            assert status not in (401, 403), (method, url, status)


async def test_a_role_lacking_the_routes_permission_gets_403(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, _):
        for method, url, accepted in operations(app):
            reduced = frozenset(Permission) - accepted
            monkeypatch.setitem(permissions.ROLE_PERMISSIONS, Role.ADMINISTRATOR, reduced)
            response = await admin.request(method, url, params={"email": "nobody@example.com"})
            assert response.status_code == 403, (method, url)
            assert response.json()["code"] == "permission_denied"


async def test_devops_operator_reaches_only_read_routes_of_its_permissions(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """SHOP-082 sweep: DevOps is allowed exactly where a held permission opens the route
    (jobs and imports reads), never on a write, and gets 403 everywhere else."""
    held = permissions.ROLE_PERMISSIONS[Role.DEVOPS_OPERATOR]
    async with signed_in(
        database_settings, clean_tables, "devops@example.com", role="devops_operator"
    ) as (app, devops, _):
        opened = []
        for method, url, accepted in operations(app):
            status = await call(devops, method, url)
            if accepted & held:
                opened.append((method, url))
                assert status not in (401, 403), (method, url, status)
            else:
                assert status == 403, (method, url, status)
        assert opened
        assert {method for method, _ in opened} == {"GET"}  # nothing that writes is open
