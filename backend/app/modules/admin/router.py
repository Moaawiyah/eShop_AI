"""Back-office endpoints under `/api/v1/admin` (FR-ADM-001, FR-ADM-002, FR-ADM-011).

EVERY route here must depend on `require_permission(...)` and every write must be listed in
`audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`; `tests/api/test_admin_guards.py` enforces both.
CSRF and Origin protection come from the `/api/v1` router and the middleware.
"""

from __future__ import annotations

from datetime import UTC, datetime
from math import ceil
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response

from app.core.permissions import Permission, parse_role
from app.database.session import SessionDep
from app.modules.admin.analytics_router import router as analytics_router
from app.modules.admin.audit_search import search_audit
from app.modules.admin.catalog_router import brand_router, category_router, product_router
from app.modules.admin.customers_router import router as customers_router
from app.modules.admin.dashboard import build_dashboard
from app.modules.admin.dashboard_schemas import DashboardPeriod, DashboardResponse
from app.modules.admin.errors import TargetNotFoundError
from app.modules.admin.orders_router import router as orders_router
from app.modules.admin.params import utc_range
from app.modules.admin.roles import RoleAdministration, StaffPage, UserWithRoles
from app.modules.admin.schemas import (
    AdminPagination,
    AdminUserListResponse,
    AdminUserResponse,
    AuditListResponse,
)
from app.modules.auth.authorization import Actor, require_permission
from app.modules.auth.dependencies import Components
from app.modules.users import normalize_email
from app.platform import audit

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown user or role (problem details)."},
    409: {"description": "Would remove the last active administrator (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
UserId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
RoleName = Annotated[str, Path(min_length=1, max_length=40, pattern=r"^[a-z_]+$")]
Manager = Annotated[Actor, require_permission(Permission.ROLES_MANAGE)]
# Granting or revoking a role is sensitive: a recent password or MFA-code check is required.
SensitiveManager = Annotated[Actor, require_permission(Permission.ROLES_MANAGE, recent_reauth=True)]
DashboardReader = Annotated[Actor, require_permission(Permission.DASHBOARD_READ)]
AuditReader = Annotated[Actor, require_permission(Permission.AUDIT_READ, Permission.AUDIT_READ_OWN)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(_no_store)])
router.include_router(orders_router)
router.include_router(analytics_router)
router.include_router(customers_router)
for _catalog_router in (product_router, category_router, brand_router):
    router.include_router(_catalog_router)


def get_role_administration(session: SessionDep, components: Components) -> RoleAdministration:
    return RoleAdministration(session, components.sessions)


RolesService = Annotated[RoleAdministration, Depends(get_role_administration)]


def _user(view: UserWithRoles) -> AdminUserResponse:
    return AdminUserResponse(
        id=view.user_id,
        email=view.email,
        display_name=view.display_name,
        is_active=view.is_active,
        roles=sorted(view.roles),
    )


def _staff(page: StaffPage) -> AdminUserListResponse:
    items = [
        AdminUserResponse(
            id=m.user_id,
            email=m.email,
            display_name=m.display_name,
            is_active=m.is_active,
            roles=sorted(m.roles),
        )
        for m in page.items
    ]
    pagination = AdminPagination(
        page=page.page,
        page_size=page.page_size,
        total_items=page.total,
        total_pages=ceil(page.total / page.page_size),
    )
    return AdminUserListResponse(items=items, pagination=pagination)


@router.get(
    "/users",
    operation_id="admin_users_list",
    summary="Back-office users with their roles (permission `roles.manage`)",
    response_model=AdminUserListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_users(
    _: Manager,
    service: RolesService,
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AdminUserListResponse:
    return _staff(await service.staff(page, page_size))


@router.get(
    "/users/by-email",
    operation_id="admin_users_find_by_email",
    summary="Find a user by exact email address (permission `roles.manage`)",
    response_model=AdminUserResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def find_user(
    _: Manager,
    service: RolesService,
    email: Annotated[str, Query(min_length=3, max_length=254)],
) -> AdminUserResponse:
    try:
        normalized = normalize_email(email)
    except ValueError:  # an address that cannot be registered cannot be found either
        raise TargetNotFoundError from None
    return _user(await service.find_by_email(normalized))


@router.put(
    "/users/{user_id}/roles/{role}",
    operation_id="admin_roles_grant",
    summary="Grant a role (idempotent); revokes the user's sessions (permission `roles.manage`)",
    response_model=AdminUserResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def grant_role(
    actor: SensitiveManager, user_id: UserId, role: RoleName, service: RolesService
) -> AdminUserResponse:
    parsed = parse_role(role)
    if parsed is None:
        raise TargetNotFoundError
    return _user(await service.grant(actor, user_id, parsed))


@router.delete(
    "/users/{user_id}/roles/{role}",
    operation_id="admin_roles_revoke",
    summary="Revoke a role; never the last active administrator (permission `roles.manage`)",
    response_model=AdminUserResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def revoke_role(
    actor: SensitiveManager, user_id: UserId, role: RoleName, service: RolesService
) -> AdminUserResponse:
    parsed = parse_role(role)
    if parsed is None:
        raise TargetNotFoundError
    return _user(await service.revoke(actor, user_id, parsed))


@router.get(
    "/audit",
    operation_id="admin_audit_search",
    summary="Search the audit log (`audit.read`; `audit.read_own`: own entries only)",
    response_model=AuditListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def search_audit_log(
    reader: AuditReader,
    session: SessionDep,
    actor_id: Annotated[int | None, Query(ge=1, le=9_223_372_036_854_775_807)] = None,
    action: Annotated[str | None, Query(max_length=100, pattern=r"^[a-z0-9_.-]+$")] = None,
    target_type: Annotated[str | None, Query(max_length=100, pattern=r"^[a-z0-9_.-]+$")] = None,
    target_id: Annotated[str | None, Query(max_length=100)] = None,
    occurred_from: Annotated[
        datetime | None, Query(alias="from", description="Inclusive, UTC (naive = UTC).")
    ] = None,
    occurred_to: Annotated[
        datetime | None, Query(alias="to", description="Exclusive, UTC (naive = UTC).")
    ] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AuditListResponse:
    start, end = utc_range(occurred_from, occurred_to)
    hidden: tuple[str, ...] = ()
    if Permission.AUDIT_READ not in reader.permissions:
        actor_id = reader.user_id  # own entries only: any `actor_id` the caller sent is ignored
        # A security entry about a refused target would reveal that the target is staff.
        hidden = audit.SECURITY_ACTIONS
    filters = audit.AuditFilters(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        occurred_from=start,
        occurred_to=end,
        exclude_actions=hidden,
    )
    return await search_audit(session, filters, page, page_size)


@router.get(
    "/dashboard",
    operation_id="admin_dashboard",
    summary="Dashboard KPIs for a UTC period (permission `dashboard.read`)",
    response_model=DashboardResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def dashboard(
    _: DashboardReader,
    session: SessionDep,
    period: Annotated[DashboardPeriod, Query(description="Window on `orders.created_at`.")] = "30d",
) -> DashboardResponse:
    return await build_dashboard(session, period, datetime.now(UTC))
