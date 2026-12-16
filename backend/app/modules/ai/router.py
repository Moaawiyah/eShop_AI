"""Assistant endpoints under `/api/v1/assistant` (SHOP-067): thin handlers over the service.

Mounted under the CSRF-protected `api_router`; both routes are unsafe methods, so a session
(guest sessions included) always exists. Replies are never cached.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response

from app.modules.ai.dependencies import AssistantServiceDep, RequesterDep
from app.modules.ai.schemas import AssistantMessageRequest, AssistantReply

PROBLEMS: dict[int | str, dict[str, Any]] = {
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Unknown, expired or foreign conversation (problem details)."},
    422: {"description": "Empty or too long message (problem details)."},
    429: {"description": "Assistant rate limit; see `Retry-After` (problem details)."},
    503: {"description": "Conversation store unavailable; retry (problem details)."},
}
ConversationPath = Annotated[str, Path(min_length=8, max_length=64, pattern=r"^[\w-]+$")]


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/assistant", tags=["assistant"], dependencies=[Depends(no_store)])


@router.post(
    "/messages",
    operation_id="assistant_send_message",
    summary="Send a message to the shopping assistant",
    response_model=AssistantReply,
    responses={code: PROBLEMS[code] for code in (403, 404, 422, 429)},
)
async def send_message(
    body: AssistantMessageRequest, who: RequesterDep, service: AssistantServiceDep
) -> AssistantReply:
    return await service.send(body, who)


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
    await service.reset(who.session_id, conversation_id, who.client_ip)
    return Response(status_code=204)
