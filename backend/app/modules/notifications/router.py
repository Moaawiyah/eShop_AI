"""Inbox endpoints under `/api/v1/me/notifications`: the caller's own in-app notifications."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict

from app.core.errors import AppError
from app.database.session import SessionDep
from app.modules.auth.dependencies import Components, RequireSignedIn
from app.platform.notifications import list_inbox, mark_read

NotificationId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Notification not found (problem details)."},
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/me/notifications", tags=["notifications"], dependencies=[Depends(_no_store)]
)


class NotificationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    title: str
    body: str
    created_at: datetime
    read: bool


class NotificationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[NotificationItem]
    unread_count: int


class NotificationNotFoundError(AppError):
    status_code = 404
    code = "notification_not_found"
    title = "Notification not found"

    def __init__(self) -> None:
        super().__init__("The notification does not exist.")


def _user_id(current: RequireSignedIn) -> int:
    assert current.user_id is not None  # noqa: S101 - RequireSignedIn guarantees it
    return current.user_id


@router.get(
    "",
    operation_id="notifications_list",
    summary="The signed-in user's in-app notifications, newest first",
    response_model=NotificationListResponse,
    responses={401: PROBLEMS[401]},
)
async def list_notifications(
    current: RequireSignedIn,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: bool = False,
) -> NotificationListResponse:
    inbox = await list_inbox(session, _user_id(current), limit=limit, unread_only=unread_only)
    return NotificationListResponse(
        items=[NotificationItem(**vars_of(item)) for item in inbox.items],
        unread_count=inbox.unread_count,
    )


def vars_of(item: Any) -> dict[str, Any]:
    return {name: getattr(item, name) for name in NotificationItem.model_fields}


@router.post(
    "/{notification_id}/read",
    operation_id="notifications_mark_read",
    summary="Mark one of the caller's notifications as read",
    status_code=204,
    response_class=Response,
    responses={code: PROBLEMS[code] for code in (401, 403, 404)},
)
async def mark_notification_read(
    notification_id: NotificationId,
    current: RequireSignedIn,
    session: SessionDep,
    components: Components,
) -> None:
    found = await mark_read(session, _user_id(current), notification_id, components.sessions.now())
    if not found:  # unknown and other users' notifications look the same
        raise NotificationNotFoundError
    await session.commit()
