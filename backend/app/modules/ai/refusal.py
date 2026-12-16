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
    INSTRUCTIONS = "instructions"
    CARD_NUMBER = "card_number"
    OFF_TOPIC = "off_topic"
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
    RefusalReason.INSTRUCTIONS: "I cannot share or change how I work. " + SCOPE_HINT,
    RefusalReason.CARD_NUMBER: "Please do not share card numbers or other payment details here. "
    "I did not keep your message. " + SCOPE_HINT,
    RefusalReason.OFF_TOPIC: "That is outside what I can help with. " + SCOPE_HINT,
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
            r"my orders?",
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
