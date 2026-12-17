"""Assistant endpoints under `/api/v1/assistant` (SHOP-067): thin handlers over the service.

Mounted under the CSRF-protected `api_router`; both routes are unsafe methods, so a session
(guest sessions included) always exists. Replies are never cached.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from app.database.session import SessionDep
from app.modules.ai.dependencies import AssistantServiceDep, RequesterDep
from app.modules.ai.errors import StreamingDisabledError
from app.modules.ai.schemas import AssistantMessageRequest, AssistantReply
from app.modules.ai.stream import stream_turn
from app.modules.ai.stream_schemas import AssistantStreamEvent

PROBLEMS: dict[int | str, dict[str, Any]] = {
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Unknown, expired or foreign conversation (problem details)."},
    409: {"description": "Parallel messages collided; nothing was stored. Send it again."},
    422: {"description": "Empty or too long message (problem details)."},
    429: {"description": "Assistant rate limit; see `Retry-After` (problem details)."},
    503: {"description": "Conversation store unavailable; retry (problem details)."},
}
BUSY = {  # the POST route also answers while degraded (Redis down), see `DegradedGuard`
    "description": "Conversation store unavailable, or the assistant is busy while degraded "
    "(`assistant_busy`); see `Retry-After` (problem details)."
}
ConversationPath = Annotated[str, Path(min_length=8, max_length=64, pattern=r"^[\w-]+$")]


class EventStreamResponse(StreamingResponse):
    """Declares `text/event-stream` as the media type documented in the OpenAPI schema."""

    media_type = "text/event-stream"


# `no-transform` keeps compressing proxies from buffering the stream; `X-Accel-Buffering` does
# the same for nginx-style proxies.
STREAM_HEADERS = {"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"}
STREAM_DESCRIPTION = (
    "Server-sent events: `status` (fixed progress labels), then, only after the answer has "
    "been validated against the catalog, `products`, `comparison` and `message` chunks, and "
    "finally `done` (the same body as the POST route) or `error` (fixed code and message). "
    "Lines starting with `:` are heartbeats. Model output is never streamed unvalidated. "
    "Admission problems (403, 404, 422, 429) are ordinary problem responses sent before the "
    "stream starts."
)


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/assistant", tags=["assistant"], dependencies=[Depends(no_store)])


@router.post(
    "/messages",
    operation_id="assistant_send_message",
    summary="Send a message to the shopping assistant",
    response_model=AssistantReply,
    responses={**{code: PROBLEMS[code] for code in (403, 404, 409, 422, 429)}, 503: BUSY},
)
async def send_message(
    body: AssistantMessageRequest, who: RequesterDep, service: AssistantServiceDep
) -> AssistantReply:
    return await service.send(body, who)


@router.post(
    "/messages/stream",
    operation_id="assistant_stream_message",
    summary="Send a message and stream the answer",
    description=STREAM_DESCRIPTION,
    response_class=EventStreamResponse,
    responses={
        200: {"model": AssistantStreamEvent, "description": "The event stream."},
        **{code: PROBLEMS[code] for code in (403, 404, 422, 429)},
    },
)
async def stream_message(
    request: Request,
    body: AssistantMessageRequest,
    who: RequesterDep,
    service: AssistantServiceDep,
    db: SessionDep,
) -> EventStreamResponse:
    """Same checks and limits as the POST route (`service.admit`), then the turn is streamed.
    A concurrent-stream slot is taken first (429 before anything is charged) and given back
    when the stream ends; the database connection goes back to the pool when the turn ends."""
    if not service.streaming:
        raise StreamingDisabledError
    slot = await service.acquire_stream_slot(who)
    try:
        admitted = await service.admit(body, who)
    except BaseException:
        if slot is not None:
            await slot.release()
        raise
    events = stream_turn(
        lambda progress: service.complete(admitted, who, progress=progress),
        service.stream_settings(),
        request.is_disconnected,
        after_turn=db.close,
        release=slot.release if slot is not None else None,
        on_turn=slot.watch if slot is not None else None,
    )
    # Also released when the response ends without the generator having run its own cleanup.
    background = BackgroundTask(slot.release) if slot is not None else None
    return EventStreamResponse(events, headers=STREAM_HEADERS, background=background)


@router.delete(
    "/conversations/{conversation_id}",
    operation_id="assistant_reset_conversation",
    summary="Forget a conversation",
    status_code=204,
    responses={code: PROBLEMS[code] for code in (403, 404, 429, 503)},
)
async def reset_conversation(
    conversation_id: ConversationPath, who: RequesterDep, service: AssistantServiceDep
) -> Response:
    await service.reset(who, conversation_id, rate_limited=True)
    return Response(status_code=204)
