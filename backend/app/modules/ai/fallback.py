"""Keyword fallback (NFR-REL-003, AC-044): the assistant's non-AI degradation path.

Cards come from the catalog's keyword search on the shopper's text (the same data and
grounding as the assistant: live prices and availability, nothing from a model). Used when
the flag is off, the provider is disabled or denied, Redis is down, a call times out or the
model's output stays invalid after the retry. Storefront browsing never depends on it.
"""

from __future__ import annotations

import logging
import re

from app.integrations.mcp import Caller, ToolError, ToolRegistry, TurnCounter
from app.modules.ai import resolve
from app.modules.ai.gateway import ToolGateway
from app.modules.ai.reply import product_views
from app.modules.ai.schemas import MAX_PRODUCTS, AssistantProduct, FallbackReason

logger = logging.getLogger(__name__)
MAX_TERMS = 6
MAX_SEARCHES = 3
PRODUCT_NOUNS = frozenset(
    {
        *("laptop", "notebook", "phone", "smartphone", "tablet", "monitor", "keyboard", "mouse"),
        *("headphone", "headset", "earbud", "speaker", "camera", "router", "ssd", "console"),
        *("charger", "tv", "television", "drive", "processor", "gpu", "webcam", "printer"),
    }
)
WORD = re.compile(r"[a-z][a-z0-9-]{1,}")
NOTICES: dict[FallbackReason, str] = {
    "ai_disabled": "The shopping assistant is turned off. Showing keyword search results instead.",
    "provider_unavailable": "The assistant is unavailable right now. "
    "Showing keyword search results instead.",
    "budget_exhausted": "The assistant has reached its usage limit. "
    "Showing keyword search results instead.",
    "timeout": "The assistant took too long. Showing keyword search results instead.",
    "invalid_output": "The assistant could not produce a reliable answer. "
    "Showing keyword search results instead.",
    "rate_limited": "The assistant is busy. Showing keyword search results instead.",
}
MESSAGE_WITH_RESULTS = "Here are the best keyword matches from the catalog for your message."
MESSAGE_WITHOUT_RESULTS = (
    "I could not find matching products by keyword. Try different words or browse the categories."
)


def keyword_queries(text: str) -> list[str]:
    """Queries to try in order: every content word, then the product noun the shopper named
    ("laptop"), then the longest word. The catalog matches every term of a query, so a full
    sentence ("a laptop for video editing") would otherwise find nothing."""
    words = list(dict.fromkeys(w for w in WORD.findall(text.lower()) if w not in resolve.FILLER))
    words = words[:MAX_TERMS]
    if not words:
        return []
    nouns = [w for w in words if w.rstrip("s") in PRODUCT_NOUNS]
    return list(dict.fromkeys([" ".join(words)[:100], *nouns[:1], max(words, key=len)]))


async def keyword_fallback(
    registry: ToolRegistry, text: str, reason: FallbackReason
) -> tuple[str, list[AssistantProduct], str]:
    """`(message, products, notice)`; never raises (an unavailable catalog gives no cards)."""
    products: list[AssistantProduct] = []
    gateway = ToolGateway(registry, Caller.anonymous(), TurnCounter(MAX_SEARCHES))
    for query in keyword_queries(text):
        try:
            result = await gateway.search(query=query, page_size=MAX_PRODUCTS)
        except Exception as error:  # the fallback must always answer
            if not isinstance(error, ToolError):
                logger.warning("Keyword fallback search failed (%s)", type(error).__name__)
            break
        products = product_views(result.items)
        if products:
            break
    message = MESSAGE_WITH_RESULTS if products else MESSAGE_WITHOUT_RESULTS
    return message, products, NOTICES[reason]
