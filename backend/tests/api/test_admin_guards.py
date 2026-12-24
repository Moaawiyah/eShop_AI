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
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.websockets import WebSocket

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
    dependant: Dependant | None  # None: a route type that cannot carry a permission guard


def admin_routes(app: FastAPI) -> list[AdminRoute]:
    """Back-office routes, flattened through every `include_router` level: everything under
    /api/v1/admin whatever its type, and every route anywhere that uses a `PermissionGuard`."""
    found = []
    for context in routing.iter_route_contexts(app.router.routes):
        original = context.original_route
        dependant = original.dependant if isinstance(original, APIRoute) else None
        path = context.path or getattr(original, "path", "")
        guarded = dependant is not None and required_guard(dependant) is not None
        if path.startswith(ADMIN_PREFIX) or guarded:
            found.append(AdminRoute(path, set(context.methods or ()), dependant))
    return found


def misplaced(app: FastAPI) -> list[str]:
    """Permission-guarded routes outside the prefix (the audit sweep would not expect them)."""
    return [r.path for r in admin_routes(app) if not r.path.startswith(ADMIN_PREFIX)]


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
        if route.dependant is None or required_permission(route.dependant) is None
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


def test_the_sweep_covers_every_route_type(make_settings: Callable[..., Settings]) -> None:
    """A guard outside the prefix and routes that are not `APIRoute` are all reported (m4-05)."""
    app = create_app(make_settings(app_env="test"))

    @app.post("/api/v1/probe-outside", dependencies=[require_permission(Permission.CATALOG_WRITE)])
    async def outside() -> None: ...

    async def plain(_: Request) -> Response:
        return Response()

    async def socket(_: WebSocket) -> None: ...

    app.router.routes.append(Route(f"{ADMIN_PREFIX}/probe-plain", plain, methods=["POST"]))
    app.router.routes.append(WebSocketRoute(f"{ADMIN_PREFIX}/probe-socket", socket))
    app.router.routes.append(Mount(f"{ADMIN_PREFIX}/probe-mount", app=FastAPI()))

    assert misplaced(app) == ["/api/v1/probe-outside"]
    assert sorted(route.split()[-1] for route in unguarded(app)) == [
        f"{ADMIN_PREFIX}/probe-mount",
        f"{ADMIN_PREFIX}/probe-plain",
        f"{ADMIN_PREFIX}/probe-socket",
    ]
    assert ("POST", "/api/v1/probe-outside") in unmapped_writes(app)
    assert ("POST", f"{ADMIN_PREFIX}/probe-plain") in unmapped_writes(app)


def test_no_guarded_route_lives_outside_the_admin_prefix(
    make_settings: Callable[..., Settings],
) -> None:
    app = create_app(make_settings(app_env="test"))
    assert misplaced(app) == []
