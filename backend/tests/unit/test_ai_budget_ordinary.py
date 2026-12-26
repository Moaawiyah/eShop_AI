"""SHOP-067: ordinary requests with a maximum must be answered, not asked about. Grouped as the
categories of the visible shopper dataset; the first group is the reviewer's."""

from __future__ import annotations

import pytest

from app.modules.ai.budget import read_budget

REVIEWER = [
    "Which Auralis headphones do you have under $200?",
    "Any Vexel or Lumora laptops under $1200?",
    "What does Vexel offer below $500?",
    "Got any mechanical keyboard with 200 keys below $30?",
    "Help me choose a phone under $600 with a good camera",
    "I travel a lot and need a light laptop under $1100",
    "Is the Lumora X5 under $900?",
    "Compare Vexel and Lumora laptops under $1000",
]
BRAND = [
    "Show me monitors that won't cost me over USD 200",
    "do you stock anything by Kestrel under $300",
    "Vexel monitors below $250 please",
    "I prefer Lumora, phones up to $700",
    "laptops from any brand except Corvane under $1000",
    "no Auralis, headphones under $150",
    "what has Nexora got under $400?",
    "are Corvane tablets available for under $350?",
    "Kestrel Audio earbuds, $80 max",
    "I only buy Vexel, so a Vexel laptop under $950",
    "is there an Auralis speaker below $120",
]
NO_MATCH = [
    "a laptop with 128GB of RAM under $100",
    "Find me a phone that costs less than $10",
    "Is there a gaming laptop for under fifty dollars?",
    "do you sell drones under $100?",
    "a smart fridge under $900",
    "any 8K projector for less than $50?",
    "I need a 100 inch TV under $200",
    "searching for a curved monitor below $15",
    "a graphics card under $25",
    "gaming chairs under $20 anyone?",
]
GIFT = [
    "a gift for my dad under $50",
    "a laptop for my old mother under $900",
    "something nice for my wife, up to $300",
    "my son starts university, a laptop under $800",
    "birthday present for a gamer, $75 budget",
    "I want to surprise my mum with a tablet under $250",
    "headphones for my brother below $90",
    "a present for my boss, no more than $60",
    "wedding gift, a camera within $500",
    "my daughter would love a phone under $400",
    "a gift under $40 for someone who cooks",
]
USE_CASE = [
    "laptop for video editing under $1500",
    "I commute daily, noise cancelling under $200",
    "a monitor for coding, budget $350",
    "I study architecture and need a laptop under $1400",
    "we stream movies every night, a TV under $700",
    "a mouse for my sore wrist under $60",
    "my kids share one tablet for homework, under $300",
    "I record podcasts, a microphone below $150",
    "a phone that survives hiking, under $500",
    "I mostly answer email, a cheap laptop under $450",
]
COMPARISON = [
    "compare two phones under $500",
    "which is better for gaming under $1200?",
    "show me the best three monitors under $300",
    "difference between your tablets below $400",
    "what are the top rated headphones under $100?",
    "rank laptops under $900 by battery life",
    "which of the earbuds under $80 has the longest battery?",
    "compare mechanical keyboards, max $150",
    "which TV under $600 has the biggest screen?",
    "can you compare routers under $120",
]
AVAILABILITY = [
    "do you have any laptops in stock under $700?",
    "what phones are available under $350",
    "can I get a monitor today for under $200",
    "is anything left under $50?",
    "which tablets can ship this week below $300",
    "are there headphones in black under $130?",
    "got a webcam under $45 right now?",
    "anything in stock for less than $25",
    "when will a console under $400 be back?",
    "do you carry SSDs under $90",
]
ORDINARY = REVIEWER + BRAND + NO_MATCH + GIFT + USE_CASE + COMPARISON + AVAILABILITY


@pytest.mark.parametrize("text", ORDINARY)
def test_an_ordinary_request_is_answered(text: str) -> None:
    found = read_budget(text)
    assert found.problem is None
    assert found.max_cents is not None
    assert found.min_cents is None


@pytest.mark.parametrize(
    ("text", "dollars"),
    [
        ("my wife wants a tv under $800", 800),
        ("a laptop under $700 that is fast enough for school", 700),
        ("I need a laptop under $800 because my old one died", 800),
        ("I was wondering if you have laptops under $900", 900),
        ("got $400, what phone should I get", 400),
        ("my budget for headphones is 100", 100),
        ("my boss pays up to $1000 for a monitor", 1000),
        ("we were hoping for a tablet under $300", 300),
    ],
)
def test_a_reason_or_a_polite_opening_is_not_evidence(text: str, dollars: int) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, found.problem) == (dollars * 100, None, None)


@pytest.mark.parametrize(
    "text",
    [
        "is $500 enough for a decent laptop?", "$300 is not enough for a laptop",
        "I got one for $400 last year", "my friend has a $900 laptop", "it was $900",
        "my brother said $700",
    ],
)  # fmt: skip
def test_real_evidence_still_asks(text: str) -> None:
    assert read_budget(text).problem in ("direction", "amount")
