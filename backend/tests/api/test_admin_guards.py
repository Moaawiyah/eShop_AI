"""Build-time guards for the back office (SHOP-040, SHOP-041; AC-019, AC-020).

* Every route under `/api/v1/admin` depends on `require_permission(...)`.
* Every non-GET admin route is registered in `ADMIN_WRITE_AUDIT_ACTIONS` (and nothing stale is).
A route added later without a permission or an audit mapping fails here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, FastAPI, routing
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.core.permissions import Permission
from app.core.settings import Settings
from app.main import create_app
from app.modules.admin.audit_actions import ADMIN_PREFIX, ADMIN_WRITE_AUDIT_ACTIONS, AuditAction
from app.modules.auth.authorization import PermissionGuard, require_permission

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class AdminRoute:
    path: str
    methods: set[str]
    dependant: Dependant


def admin_routes(app: FastAPI) -> list[AdminRoute]:
    """Routes under /api/v1/admin, flattened through every `include_router` level."""
    found = []
    for context in routing.iter_route_contexts(app.router.routes):
        original = context.original_route
        if (
            isinstance(original, APIRoute)
            and context.path is not None
            and context.path.startswith(ADMIN_PREFIX)
        ):
            found.append(AdminRoute(context.path, set(context.methods or ()), original.dependant))
    return found


def required_guard(dependant: Dependant) -> PermissionGuard | None:
    """The first `PermissionGuard` in the dependency tree, if any."""
    for sub in dependant.dependencies:
        if isinstance(sub.call, PermissionGuard):
            return sub.call
        found = required_guard(sub)
        if found is not None:
            return found
    return None


def required_permission(dependant: Dependant) -> Permission | None:
    """The primary permission of the route's guard, if any."""
    guard = required_guard(dependant)
    return None if guard is None else guard.permission


def unguarded(app: FastAPI) -> list[str]:
    return [
        f"{sorted(route.methods)} {route.path}"
        for route in admin_routes(app)
        if required_permission(route.dependant) is None
    ]


def unmapped_writes(app: FastAPI) -> set[tuple[str, str]]:
    writes = {
        (method, route.path)
        for route in admin_routes(app)
        for method in route.methods
        if method not in SAFE_METHODS
    }
    return writes - set(ADMIN_WRITE_AUDIT_ACTIONS)


def test_admin_routes_exist(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(app_env="test"))
    assert len(admin_routes(app)) >= 5


def test_every_admin_route_requires_a_permission(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(app_env="test"))
    assert unguarded(app) == []


def test_every_admin_write_route_has_an_audit_action(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test"))
    assert unmapped_writes(app) == set()


def test_registry_has_no_stale_entries(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(app_env="test"))
    declared = {(method, route.path) for route in admin_routes(app) for method in route.methods}
    assert set(ADMIN_WRITE_AUDIT_ACTIONS) <= declared
    assert all(isinstance(action, AuditAction) for action in ADMIN_WRITE_AUDIT_ACTIONS.values())


def test_the_guards_detect_an_unprotected_or_unaudited_route(
    make_settings: Callable[..., Settings],
) -> None:
    """The guards themselves work: a bad route added to a copy of the app is reported."""
    app = create_app(make_settings(app_env="test"))

    @app.post(f"{ADMIN_PREFIX}/probe-unguarded")
    async def unguarded_probe() -> None: ...

    @app.delete(
        f"{ADMIN_PREFIX}/probe-guarded-unaudited",
        dependencies=[require_permission(Permission.DASHBOARD_READ)],
    )
    async def unaudited_probe() -> None: ...

    @app.get(f"{ADMIN_PREFIX}/probe-via-depends", dependencies=[Depends(lambda: None)])
    async def other_dependency() -> None: ...

    assert sorted(unguarded(app)) == [
        "['GET'] /api/v1/admin/probe-via-depends",
        "['POST'] /api/v1/admin/probe-unguarded",
    ]
    assert unmapped_writes(app) == {
        ("POST", f"{ADMIN_PREFIX}/probe-unguarded"),
        ("DELETE", f"{ADMIN_PREFIX}/probe-guarded-unaudited"),
    }
