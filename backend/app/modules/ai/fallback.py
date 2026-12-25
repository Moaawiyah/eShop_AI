"""Keyword fallback (NFR-REL-003, AC-044): the assistant's non-AI degradation path.

Cards come from the catalog's keyword search on the shopper's text (the same data and
grounding as the assistant: live prices and availability, nothing from a model). Used when
the flag is off, the provider is disabled or denied, Redis partly fails, a call times out or the
model's output stays invalid after the retry. Storefront browsing never depends on it. A failed
search is reported as failed, never as "nothing matches".
"""

from __future__ import annotations

import logging
import re

from app.integrations.mcp import ToolError
from app.modules.ai import resolve, templates
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.gateway import ToolGateway
from app.modules.ai.reply import product_views
from app.modules.ai.schemas import MAX_PRODUCTS, AssistantProduct, FallbackReason
from app.modules.catalog import search_glossary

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
MESSAGE_SEARCH_FAILED = (  # a failed search says nothing about what the catalog holds
    "The catalog search failed just now, so I cannot say whether anything matches. "
    "Please try again in a moment."
)
NOTICE_SEARCH_FAILED = "Nothing about your request was checked against the catalog."
NOTICE_UNFILTERED = (
    "The assistant could not finish its catalog search. Showing keyword search results instead; "
    "your price limits and filters were not applied."
)
MESSAGE_TRY_AGAIN = (  # the turn's tool-call cap is spent: no further search is allowed
    "I could not finish a search for your message this time. Please try again in a moment."
)


def keyword_queries(text: str) -> list[str]:
    """Queries to try in order: every content word, then the product noun the shopper named
    ("laptop"), then the longest word. The catalog matches every term of a query, so a full
    sentence ("a laptop for video editing") would otherwise find nothing. Product nouns include
    the search glossary's product-type words ("cellphone"), which the catalog search expands."""
    words = list(dict.fromkeys(w for w in WORD.findall(text.lower()) if w not in resolve.FILLER))
    words = words[:MAX_TERMS]
    if not words:
        return []
    nouns = [
        w for w in words if w.rstrip("s") in PRODUCT_NOUNS or search_glossary.is_category_word(w)
    ]
    return list(dict.fromkeys([" ".join(words)[:100], *nouns[:1], max(words, key=len)]))


async def keyword_fallback(
    tools: ToolGateway, text: str, reason: FallbackReason, *, max_searches: int = MAX_SEARCHES
) -> tuple[str, list[AssistantProduct], str]:
    """`(message, products, notice)`; never raises (an unavailable catalog gives no cards).

    `tools` carries the turn's counter, so the cap `AI_MAX_TOOL_CALLS_PER_TURN` holds across the
    graph and this fallback (ADR-0022 decision 4): at most `min(max_searches, remaining)`
    searches, none when the graph spent the cap (a fixed "try again" reply then). When a search
    of this turn failed and nothing was found, the reply says so and never "no match"."""
    products: list[AssistantProduct] = []
    queries = keyword_queries(text)
    allowed = min(max_searches, tools.remaining)
    if queries and allowed < 1:
        return MESSAGE_TRY_AGAIN, products, NOTICES[reason]
    for query in queries[:allowed]:
        try:
            result = await tools.search(query=query, page_size=MAX_PRODUCTS)
        except Exception as error:  # the fallback must always answer
            if not isinstance(error, ToolError | AssistantDegraded):
                logger.warning("Keyword fallback search failed (%s)", type(error).__name__)
            break
        products = product_views(result.items)
        if products:
            break
    if tools.failure is not None:
        if products:
            return MESSAGE_WITH_RESULTS, products, NOTICE_UNFILTERED
        return MESSAGE_SEARCH_FAILED, products, NOTICE_SEARCH_FAILED
    empty = MESSAGE_WITHOUT_RESULTS if queries else templates.ASK_KIND  # nothing was searched
    message = MESSAGE_WITH_RESULTS if products else empty
    return message, products, NOTICES[reason]
