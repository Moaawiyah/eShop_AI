"""Assistant endpoints under `/api/v1/assistant` (SHOP-067)."""

from __future__ import annotations

import secrets
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response

from app.modules.ai.schemas import AssistantMessageRequest, AssistantReply

PROBLEMS: dict[int | str, dict[str, Any]] = {
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Unknown, expired or foreign conversation (problem details)."},
    422: {"description": "Empty or too long message (problem details)."},
    429: {"description": "Assistant rate limit; see `Retry-After` (problem details)."},
}
ConversationPath = Annotated[str, Path(min_length=8, max_length=64, pattern=r"^[\w-]+$")]

router = APIRouter(prefix="/assistant", tags=["assistant"])


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.post(
    "/messages",
    operation_id="assistant_send_message",
    summary="Send a message to the shopping assistant",
    response_model=AssistantReply,
    responses={code: PROBLEMS[code] for code in (403, 404, 422, 429)},
    dependencies=[Depends(no_store)],
)
async def send_message(body: AssistantMessageRequest) -> AssistantReply:
    return AssistantReply(
        conversation_id=body.conversation_id or secrets.token_urlsafe(16),
        mode="keyword_fallback",
        intent=None,
        message="The assistant is not available right now. You can still search the catalog.",
        products=[],
        comparison=None,
        notice="Showing keyword search instead of the assistant.",
        fallback_reason="ai_disabled",
        budget_cents=None,
        suggestions=[],
    )


@router.delete(
    "/conversations/{conversation_id}",
    operation_id="assistant_reset_conversation",
    summary="Forget a conversation",
    status_code=204,
    responses={code: PROBLEMS[code] for code in (403, 404)},
    dependencies=[Depends(no_store)],
)
async def reset_conversation(conversation_id: ConversationPath) -> Response:
    return Response(status_code=204)
