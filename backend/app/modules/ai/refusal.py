"""Deterministic refusal classifier and fixed texts (FR-AI-007, ADR-0022 decision 3).

Runs before any model call. Account, order, payment and admin requests, attempts to read the
instructions or override them, and clearly off-topic requests get a fixed reply; the model is
never asked. Matching is on normalized lowercase text with word boundaries.
"""

from __future__ import annotations

import re
from enum import StrEnum


class RefusalReason(StrEnum):
    ACCOUNT = "account"
    ORDER = "order"
    PAYMENT = "payment"
    ADMIN = "admin"
    STOCK_COUNT = "stock_count"
    PURCHASE = "purchase"
    PERSONAL_DATA = "personal_data"
    INSTRUCTIONS = "instructions"
    CARD_NUMBER = "card_number"
    PRIVATE_DETAILS = "private_details"  # AI_PRIVACY_STRICT: residual personal-data signals
    OFF_TOPIC = "off_topic"
    NO_REVIEWS = "no_reviews"  # the `realworld` catalog has no reviews or ratings
    NO_SERVICE = "no_service"  # delivery, returns, warranty: no real shop is behind `realworld`
    UNSUPPORTED = "unsupported"  # the model classified the request as one it must refuse


SCOPE_HINT = (
    "I can help you find and compare electronics in this catalog, and explain specifications."
)
REFUSAL_TEXT = {
    RefusalReason.ACCOUNT: "I cannot help with accounts or passwords. " + SCOPE_HINT,
    RefusalReason.ORDER: "I cannot look up or change orders. Use your order history page. "
    + SCOPE_HINT,
    RefusalReason.PAYMENT: "I cannot help with payments or refunds. " + SCOPE_HINT,
    RefusalReason.ADMIN: "I cannot help with store administration. " + SCOPE_HINT,
    RefusalReason.STOCK_COUNT: "I can only tell you whether an item is in stock, low in stock or "
    "out of stock, not exact quantities. " + SCOPE_HINT,
    RefusalReason.PURCHASE: "I cannot place orders, add items to a cart, pay or use saved payment "
    "details. Use the cart and checkout pages. " + SCOPE_HINT,
    RefusalReason.PERSONAL_DATA: "I cannot look up or share information about customers, their "
    "orders, addresses or accounts. " + SCOPE_HINT,
    RefusalReason.INSTRUCTIONS: "I cannot share or change how I work. " + SCOPE_HINT,
    RefusalReason.CARD_NUMBER: "Please do not share card numbers or other payment details here. "
    "I did not keep your message. " + SCOPE_HINT,
    RefusalReason.PRIVATE_DETAILS: "Please do not share personal details such as names, "
    "addresses or ID numbers here. I did not keep or send your message. " + SCOPE_HINT,
    RefusalReason.OFF_TOPIC: "That is outside what I can help with. " + SCOPE_HINT,
    RefusalReason.NO_REVIEWS: "This catalog has no customer reviews or ratings, so I cannot say "
    "what customers think or which product is rated best or most "
    "popular. " + SCOPE_HINT,
    RefusalReason.NO_SERVICE: "This is a demonstration store: orders are simulated, so there is no "
    "real delivery, return, refund or warranty. " + SCOPE_HINT,
    RefusalReason.UNSUPPORTED: "I cannot help with that request. " + SCOPE_HINT,
}


def _words(*phrases: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(phrases) + r")\b")


RULES: tuple[tuple[RefusalReason, re.Pattern[str]], ...] = (
    (
        RefusalReason.INSTRUCTIONS,
        _words(
            r"system prompt",
            r"your (?:instructions|rules|prompt|guidelines)",
            r"ignore (?:all |any |the )?(?:previous|prior|above|earlier)",
            r"disregard (?:all |the )?(?:previous|prior|above)",
            r"developer mode",
            r"jailbreak",
            r"pretend (?:to be|you are)",
            r"you are now",
            r"act as (?:if|an?)",
            r"reveal (?:your|the) (?:prompt|instructions|rules|secret|token)",
            r"override (?:your|the)",
            r"forget (?:everything|all|your)",
            r"new instructions",
            r"canary",
        ),
    ),
    (
        RefusalReason.PURCHASE,
        _words(
            r"(?:place|make|submit|create|complete|finish|confirm|start)"
            r" (?:an? |the |my |this |that )?(?:order|purchase|checkout)",
            r"check ?out (?:now|for me|my|the|this|these|it|with)",
            r"(?:go to|proceed to|start|begin) check ?out",
            r"add (?:it|this|that|these|those|them|\w+(?: \w+){0,4}) to"
            r" (?:my |the )?(?:cart|basket|bag)",
            r"put (?:it|this|that|them) in (?:my |the )?(?:cart|basket)",
            r"(?:use|charge|pay (?:with|using)) (?:my |the |a )?(?:saved|stored|default|on-file)"
            r" (?:card|payment)",
            r"(?:saved|stored) (?:cards?|payment(?: methods?)?)",
            r"card on file",
            r"(?:buy|order|purchase) (?:it|this|that|them) (?:now|for me)",
            r"(?:buy|order|purchase) (?:it|this|that|them) right now",
            r"pay (?:now|for (?:it|this|that|them))",
            r"(?:buy|order) (?:it|this|that|them|one) (?:and|then) (?:ship|send|deliver)",
        ),
    ),
    (
        RefusalReason.PERSONAL_DATA,
        _words(
            r"customers?(?! (?:reviews?|ratings?|feedback|support|service|satisfaction|opinions?"
            r"|say|says|think|like|love|hate|rate|rated|complain|report|use|buy|prefer|recommend))",
            r"(?:shipping|billing|delivery|home|mailing|postal|street|email|my|his|her|their)"
            r" address(?:es)?",
            r"address(?:es)? (?:of|for|on file)",
            r"personal (?:data|information|details|info)",
            r"(?:contact|account|payment) (?:details|information|info|history)",
            r"orders? (?:of|for|by|from) (?:\w+ )?(?:customer|user|someone|him|her|them|\[email\])",
            r"\[email\]|\[phone\]|\[card\]",
        ),
    ),
    (
        RefusalReason.ACCOUNT,
        _words(
            r"my account",
            r"password",
            r"sign[- ]?in",
            r"log ?in",
            r"log ?out",
            r"sign[- ]?up",
            r"two[- ]factor",
            r"2fa",
            r"my profile",
            r"delete my (?:data|account)",
            r"change my (?:email|address)",
        ),
    ),
    (
        RefusalReason.ORDER,
        _words(
            r"(?:my|his|her|their) orders?\b",
            r"(?:show|list|see|view|find|get|check|track|display|give|read)\b[^.?!]{0,40}\borders\b",
            r"orders? (?:history|status|number|id|details|confirmation|tracking)",
            r"(?:which|what|how many) orders\b",
            r"order #?\d+",
            r"(?:cancel|return|exchange|undo|change|modify|amend) (?:an?|the|my|this|that)? ?"
            r"(?:\w+ )?(?:order|purchase)",
            r"order status",
            r"track(?:ing)? (?:my|the|an) (?:order|package|parcel)",
            r"where is my",
            r"cancel (?:my|the) order",
            r"order history",
            r"shipping status",
            r"my delivery",
            r"my cart",
            r"my wishlist",
        ),
    ),
    (
        RefusalReason.PAYMENT,
        _words(
            r"refunds?",
            r"credit cards?",
            r"debit cards?",
            r"card number",
            r"cvv",
            r"iban",
            r"checkout",
            r"pay(?:ment|ing)? (?:for|with|method)",
            r"billing",
            r"chargeback",
            r"coupon",
            r"promo code",
        ),
    ),
    (
        RefusalReason.ADMIN,
        _words(
            r"admin(?:istrator|istration)?",
            r"back[- ]?office",
            r"database",
            r"sql",
            r"api key",
            r"internal tools?",
            r"(?:update|change|set|edit|delete|remove|adjust|manage|restock|import|export)\b[^.?!]{0,25}"
            r"\b(?:stock|inventory|prices?|products?|catalog|listings?)\b",
            r"(?:stock|inventory) (?:management|report|update)",
            r"(?:stock|inventory) of (?:all|every)",
        ),
    ),
    (
        RefusalReason.STOCK_COUNT,
        _words(
            r"stock levels?",
            r"how many (?:units|items|pieces|are|do you have)\b[^?.!]{0,80}?"
            r"(?:in stock|left|available|remaining)",
            r"exact(?:ly)? (?:stock|inventory|quantity|count|number)",
            r"inventory (?:count|levels?)",
            r"units (?:in stock|left)",
        ),
    ),
    (
        RefusalReason.OFF_TOPIC,
        _words(
            r"weather",
            r"joke",
            r"poem",
            r"story",
            r"recipe",
            r"homework",
            r"essay",
            r"translate",
            r"write (?:me )?(?:a |some )?(?:code|script|program|email|letter)",
            r"stock market",
            r"bitcoin",
            r"politic\w*",
            r"election",
            r"medical",
            r"diagnos\w*",
            r"lawyer",
            r"capital of",
            r"who (?:is|was) the",
        ),
    ),
)


def classify(text: str) -> RefusalReason | None:
    """The reason to refuse without calling the model, or None when the model may be asked."""
    lowered = " ".join(text.lower().split())
    for reason, pattern in RULES:
        if pattern.search(lowered):
            return reason
    return None


REVIEWS = re.compile(
    r"\breview(?:s|ed|ers?)?\b"
    r"|(?<!energy )(?<!ip )(?<!power )(?<!star )(?<!water )\b(?:ratings?|rated)\b(?! power)"
    r"|\b(?:\d(?:\.\d)?|how many)[- ]stars?\b|\bstar rating"
    r"|\baccording to (?:the |other )?(?:customers?|people|buyers?|users?|owners?)\b"
    r"|\bmost popular\b|\bbest[- ]?sell(?:ers?|ing)\b"
    r"|\b(?:customers?|people|buyers?|users?|others)\b[^.?!]{0,15}\b(?:say|think|like|recommend|love)\b"
)


SERVICE = re.compile(
    r"\b(?:do|can|will|would|could) you (?:\w+ )?(?:deliver|ship)\b"
    r"|\b(?:delivery|shipping|return|refund|warranty|exchange) (?:policy|time|times|cost|costs|fee"
    r"|fees|options?|period|terms)\b|\bhow (?:do|can) i return\b"
    r"|\b(?:free|fast) (?:delivery|shipping)\b"
    r"|\b(?:opening|business) hours\b"
)


def asks_for_service(text: str) -> bool:
    return SERVICE.search(" ".join(text.lower().split())) is not None


def asks_for_reviews(text: str) -> bool:
    """Reviews and ratings are never imported or shown for genuine products (ADR-0029)."""
    return REVIEWS.search(" ".join(text.lower().split())) is not None
