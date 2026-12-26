"""The assistant HTTP contract (SHOP-067; the frontend builds against exactly these models).

Product cards carry live catalog data only (prices, availability, images come from the
database, never from model text). `message` and `reason` are plain text: clients must render
them as text, never as HTML or markdown.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

AssistantMode = Literal["assistant", "keyword_fallback", "refusal", "no_match"]
AssistantIntent = Literal["recommend", "compare", "explain_spec", "refuse", "unknown"]
FallbackReason = Literal[
    "ai_disabled",
    "provider_unavailable",
    "budget_exhausted",
    "timeout",
    "invalid_output",
    "rate_limited",
]
Availability = Literal["in_stock", "low_stock", "out_of_stock"]

MAX_REPLY_CHARS = 2000
MAX_PRODUCTS = 6
MAX_SUGGESTIONS = 4
ABSOLUTE_MESSAGE_CEILING = 20_000  # the hard upper bound of AI_MAX_MESSAGE_CHARS
ConversationId = Annotated[str, StringConstraints(min_length=8, max_length=64, pattern=r"^[\w-]+$")]


class AssistantModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssistantMessageRequest(AssistantModel):
    """The configured `AI_MAX_MESSAGE_CHARS` (default 2000) is enforced by the service (422)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    conversation_id: ConversationId | None = Field(
        default=None, description="Opaque ID from an earlier reply; omit to start a conversation."
    )
    message: str = Field(
        min_length=1,
        max_length=ABSOLUTE_MESSAGE_CEILING,
        description="1 to `AI_MAX_MESSAGE_CHARS` characters (default 2000, enforced by the "
        "server with a 422 `message_too_long`); the schema carries the setting's hard ceiling.",
    )


class AssistantProduct(AssistantModel):
    product_id: int
    slug: str
    name: str
    brand: str
    category_slug: str
    price_cents: int = Field(description="USD cents, from the live catalog.")
    list_price_cents: int | None
    availability: Availability
    image_url: str | None
    rating_average: float | None
    rating_count: int
    reason: str | None = Field(
        default=None, description="Why it fits (validated plain text, never contains prices)."
    )


class AssistantComparisonRow(AssistantModel):
    key: str
    name: str
    unit: str | None
    cells: list[str | None]
    differs: bool


class AssistantComparison(AssistantModel):
    slugs: list[str]
    rows: list[AssistantComparisonRow]


class AssistantReply(AssistantModel):
    conversation_id: str
    mode: AssistantMode
    intent: AssistantIntent | None
    message: str = Field(max_length=MAX_REPLY_CHARS, description="Plain text.")
    products: list[AssistantProduct] = Field(max_length=MAX_PRODUCTS)
    comparison: AssistantComparison | None
    notice: str | None = Field(default=None, description="Plain text shown with the answer.")
    fallback_reason: FallbackReason | None
    budget_cents: int | None = Field(
        description="The budget the assistant applied (USD cents), when one was understood."
    )
    min_budget_cents: int | None = Field(
        description="The minimum price the assistant applied (USD cents), when one was understood."
    )
    suggestions: list[str] = Field(max_length=MAX_SUGGESTIONS)
