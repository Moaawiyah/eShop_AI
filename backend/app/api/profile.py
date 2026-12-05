"""Customer profile and saved-address endpoints under `/api/v1/me` (FR-PROF-001, FR-PROF-002).

These routes combine the auth dependency (`RequireCustomer`) with the users module, which may
not import auth itself, so they live in the API layer. Every handler works on the signed-in
customer's own data only: there is no user identifier in any path, and another customer's
address answers 404.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response

from app.core.addresses import PostalAddress
from app.database.session import SessionDep
from app.modules.auth.dependencies import RequireCustomer
from app.modules.auth.errors import NotAuthenticatedError
from app.modules.users import AddressBook, SavedAddress, UsersService
from app.modules.users.schemas import (
    AddressCreateRequest,
    AddressListResponse,
    AddressResponse,
    AddressUpdateRequest,
    ProfileResponse,
    ProfileUpdateRequest,
)

AddressId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Address not found (problem details)."},
    409: {"description": "Address limit reached (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/me", tags=["profile"], dependencies=[Depends(_no_store)])


def _user_id(customer: RequireCustomer) -> int:
    assert customer.user_id is not None  # noqa: S101 - RequireCustomer guarantees it
    return customer.user_id


UserId = Annotated[int, Depends(_user_id)]


def _address(saved: SavedAddress) -> AddressResponse:
    return AddressResponse(
        id=saved.id,
        is_default=saved.is_default,
        created_at=saved.created_at,
        **saved.address.model_dump(),
    )


@router.get(
    "",
    operation_id="profile_get",
    summary="The signed-in customer's profile",
    response_model=ProfileResponse,
    responses={401: PROBLEMS[401]},
)
async def get_profile(user_id: UserId, session: SessionDep) -> ProfileResponse:
    user = await UsersService(session).get_by_id(user_id)
    if user is None or not user.is_active:
        raise NotAuthenticatedError
    return ProfileResponse(email=user.email, display_name=user.display_name)


@router.patch(
    "",
    operation_id="profile_update",
    summary="Change the display name",
    response_model=ProfileResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def update_profile(
    body: ProfileUpdateRequest, user_id: UserId, session: SessionDep
) -> ProfileResponse:
    user = await UsersService(session).update_display_name(user_id, body.display_name)
    if user is None:
        raise NotAuthenticatedError
    return ProfileResponse(email=user.email, display_name=user.display_name)


@router.get(
    "/addresses",
    operation_id="addresses_list",
    summary="Saved addresses (the default first)",
    response_model=AddressListResponse,
    responses={401: PROBLEMS[401]},
)
async def list_addresses(user_id: UserId, session: SessionDep) -> AddressListResponse:
    saved = await AddressBook(session).for_user(user_id)
    saved.sort(key=lambda item: (not item.is_default, item.id))
    return AddressListResponse(items=[_address(item) for item in saved])


@router.post(
    "/addresses",
    operation_id="addresses_create",
    summary="Save an address (at most 10; the first one becomes the default)",
    status_code=201,
    response_model=AddressResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 409, 422)},
)
async def create_address(
    body: AddressCreateRequest, user_id: UserId, session: SessionDep
) -> AddressResponse:
    address = PostalAddress.model_validate(body.model_dump(exclude={"is_default"}))
    saved = await AddressBook(session).create(user_id, address, is_default=body.is_default)
    return _address(saved)


@router.patch(
    "/addresses/{address_id}",
    operation_id="addresses_update",
    summary="Change fields of a saved address or make it the default",
    response_model=AddressResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def update_address(
    address_id: AddressId, body: AddressUpdateRequest, user_id: UserId, session: SessionDep
) -> AddressResponse:
    saved = await AddressBook(session).update(
        user_id, address_id, body.changes(), is_default=body.is_default
    )
    return _address(saved)


@router.delete(
    "/addresses/{address_id}",
    operation_id="addresses_delete",
    summary="Delete a saved address (orders keep their own copy)",
    status_code=204,
    response_class=Response,
    responses={code: PROBLEMS[code] for code in (401, 403, 404)},
)
async def delete_address(address_id: AddressId, user_id: UserId, session: SessionDep) -> None:
    await AddressBook(session).delete(user_id, address_id)
