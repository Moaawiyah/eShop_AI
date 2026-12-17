"""The server-sent events of a streamed assistant turn (SHOP-071, ADR-0022 section 5).

On the wire an event is `event: <name>` plus one `data: <json>` line; the models below describe
the `{event, data}` pair so the OpenAPI document (and the generated client types) carry them.
Every payload is server-built from validated data: `status` carries a fixed label, `products`
and `comparison` are rebuilt from live catalog data after grounding, `message` chunks are
slices of the validated reply text and `done` is the same body as the plain POST. Model tokens
are never streamed. Clients render all text as text (never HTML).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from app.modules.ai.progress import Stage
from app.modules.ai.schemas import (
    AssistantComparison,
    AssistantModel,
    AssistantProduct,
    AssistantReply,
)

StreamErrorCode = Literal["stream_timeout", "assistant_error"]
# Fixed texts: an error event never carries exception text or any internal detail.
ERROR_MESSAGES: dict[StreamErrorCode, str] = {
    "stream_timeout": "The answer took too long. Please try again.",
    "assistant_error": "The assistant could not answer right now. Please try again.",
}


class StatusData(AssistantModel):
    stage: Stage


class StatusEvent(AssistantModel):
    """Progress label (`understanding`, `searching`, `comparing`, `writing`): fixed values."""

    event: Literal["status"]
    data: StatusData


class ProductsData(AssistantModel):
    products: list[AssistantProduct]


class ProductsEvent(AssistantModel):
    """Product cards, sent once, after grounding; same objects as `done.data.products`."""

    event: Literal["products"]
    data: ProductsData


class ComparisonData(AssistantModel):
    comparison: AssistantComparison


class ComparisonEvent(AssistantModel):
    """The comparison table, after grounding; same object as `done.data.comparison`."""

    event: Literal["comparison"]
    data: ComparisonData


class MessageData(AssistantModel):
    text: str = Field(description="A slice of the validated reply text; plain text.")


class MessageEvent(AssistantModel):
    """Consecutive chunks concatenate to exactly `done.data.message`."""

    event: Literal["message"]
    data: MessageData


class ErrorData(AssistantModel):
    code: StreamErrorCode
    message: str


class ErrorEvent(AssistantModel):
    """Terminal: the stream ends after it and no `done` follows."""

    event: Literal["error"]
    data: ErrorData


class DoneEvent(AssistantModel):
    """Terminal and authoritative: the complete reply, identical in shape to the POST body."""

    event: Literal["done"]
    data: AssistantReply


AssistantStreamEvent = Annotated[
    StatusEvent | ProductsEvent | ComparisonEvent | MessageEvent | ErrorEvent | DoneEvent,
    Field(discriminator="event"),
]
