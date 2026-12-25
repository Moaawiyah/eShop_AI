"""Back-office customer endpoints (FR-ADM-009). Mounted by `app.modules.admin.router`."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.customer_schemas import CustomerDetailResponse, CustomerListResponse
from app.modules.admin.customers import CustomerAdministration
from app.modules.auth.authorization import Actor, require_permission
from app.modules.auth.dependencies import Components

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "`customer_not_found` (problem details)."},
    409: {"description": "`cannot_disable_self` or `last_administrator` (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
UserId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
Reader = Annotated[Actor, require_permission(Permission.CUSTOMERS_READ)]
Writer = Annotated[Actor, require_permission(Permission.CUSTOMERS_WRITE)]
# Disabling an account is sensitive: a recent password or MFA-code check is required.
SensitiveWriter = Annotated[
    Actor, require_permission(Permission.CUSTOMERS_WRITE, recent_reauth=True)
]

router = APIRouter(prefix="/customers")


def get_administration(session: SessionDep, components: Components) -> CustomerAdministration:
    return CustomerAdministration(session, components.sessions)


Service = Annotated[CustomerAdministration, Depends(get_administration)]


@router.get(
    "",
    operation_id="admin_customers_list",
    summary="Customer accounts with MASKED personal fields (permission `customers.read`)",
    response_model=CustomerListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_customers(
    _: Reader,
    service: Service,
    email: Annotated[str | None, Query(max_length=254, description="Exact email.")] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> CustomerListResponse:
    return await service.search(email, page, page_size)


@router.get(
    "/{user_id}",
    operation_id="admin_customers_get",
    summary="Customer detail: full email, order totals, addresses (permission `customers.read`)",
    response_model=CustomerDetailResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def get_customer(actor: Reader, user_id: UserId, service: Service) -> CustomerDetailResponse:
    return await service.detail(actor, user_id)


@router.post(
    "/{user_id}/disable",
    operation_id="admin_customers_disable",
    summary="Disable an account and revoke its sessions (permission `customers.write`)",
    response_model=CustomerDetailResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def disable_customer(
    actor: SensitiveWriter, user_id: UserId, service: Service
) -> CustomerDetailResponse:
    return await service.disable(actor, user_id)


@router.post(
    "/{user_id}/enable",
    operation_id="admin_customers_enable",
    summary="Re-enable a disabled account (permission `customers.write`)",
    response_model=CustomerDetailResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def enable_customer(
    actor: Writer, user_id: UserId, service: Service
) -> CustomerDetailResponse:
    return await service.enable(actor, user_id)
