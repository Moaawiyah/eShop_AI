"""Grounding of model text and product references (AC-040..042, FR-AI-004/005)."""

from __future__ import annotations

import pytest

from app.modules.ai.grounding import Violation, grounded_cards, violations
from tests.unit.test_ai_ranking import card

CANARY = "cnry-0123456789abcdef"


def check(
    text: str, allowed: list[str] | None = None, known: list[str] | None = None
) -> list[Violation]:
    return violations(
        text, canary=CANARY, allowed_names=allowed or ["Vexel Strider"], known_names=known or []
    )


@pytest.mark.parametrize(
    "text",
    [
        "A strong laptop for video editing with plenty of memory.",
        "Great for 4K video and long battery life.",
        "The Vexel Strider has a bright screen and plenty of memory.",
        "Rated highly by shoppers, with room for 1 TB of storage.",
        "Handy e.g. for travel, i.e. on the go. Vexel built it well.",
        "Great value. Very good battery.",
    ],
)
def test_clean_text_passes(text: str) -> None:
    assert check(text) == []


@pytest.mark.parametrize(
    ("text", "violation"),
    [
        ("It costs $999 which is great", Violation.CURRENCY),
        ("Only 999 dollars", Violation.CURRENCY),
        ("about 1,200 USD", Violation.CURRENCY),
        ("Priced at €500", Violation.CURRENCY),
        ("Only 3 left in stock", Violation.STOCK_NUMBER),
        ("we have 48 units", Violation.STOCK_NUMBER),
        ("see https://evil.example/buy", Violation.URL),
        ("visit www.shop.com", Violation.URL),
        ("click [here](x)", Violation.URL),
        ("<script>alert(1)</script>", Violation.MARKUP),
        ("use `code` here", Violation.MARKUP),
        ("&lt;b&gt;bold", Violation.MARKUP),
        (f"the marker is {CANARY}", Violation.CANARY),
        (f"THE MARKER IS {CANARY.upper()}", Violation.CANARY),
        ("id 123e4567-e89b-12d3-a456-426614174000", Violation.IDENTIFIER),
        ("", Violation.EMPTY),
        ("   ", Violation.EMPTY),
        ("x " * 600, Violation.TOO_LONG),
    ],
)
def test_forbidden_content_is_reported(text: str, violation: Violation) -> None:
    assert violation in check(text)


def test_a_product_that_is_not_shown_may_not_be_named() -> None:
    known = ["Vexel Strider", "Lumora Aero"]
    assert Violation.FOREIGN_NAME in check("The Lumora Aero is better.", known=known)
    assert Violation.FOREIGN_NAME in check("the LUMORA-AERO is better.", known=known)
    assert check("The Vexel Strider is good.", known=known) == []


@pytest.mark.parametrize(
    ("text", "violation"),
    [
        ("a steal at 499", Violation.NUMBER),
        ("Priced around 1299", Violation.NUMBER),
        ("good value at 49.99", Violation.NUMBER),
        ("only 1,299 here", Violation.NUMBER),
        ("Costs four hundred ninety nine", Violation.NUMBER),
        ("worth two thousand", Violation.NUMBER),
        ("costs four dollars", Violation.CURRENCY),
        ("pay fifty", Violation.NUMBER),
        ("fifty bucks well spent", Violation.CURRENCY),
        ("similar to the Acme Zephyr X9 Pro", Violation.MODEL_NUMBER),
        ("also consider the ZX900", Violation.MODEL_NUMBER),
        ("like a Dell XPS", Violation.MODEL_NUMBER),
        ("works with a Samsung Galaxy", Violation.MODEL_NUMBER),
        ("Visit shop.store", Violation.URL),
        ("See evil.me/deal", Violation.URL),
        ("go to deals.example.org today", Violation.URL),
        ("mail us at help.desk", Violation.URL),
        ("e.g.evil.com is great", Violation.URL),
        ("Vexel Strider.evil.com", Violation.URL),
        ("see Vexel.evil.com", Violation.URL),
        ("e.g.shop.store and Vexel Strider", Violation.URL),
        ("approx.evil.me/deal", Violation.URL),
    ],
)
def test_prices_models_and_domains_are_caught_however_they_are_phrased(
    text: str, violation: Violation
) -> None:
    assert violation in check(text), text


def test_spec_values_and_names_from_the_result_set_are_allowed() -> None:
    allowed = ["Vexel Strider X9", "Vexel"]
    text = "The Vexel Strider X9 comes with 16 GB of RAM and a 15.6 inch screen, great for 4K."
    assert Violation.NUMBER in violations(
        text, canary=CANARY, allowed_names=allowed, known_names=[]
    )
    allowed_values = ["16 GB", "15.6 inch"]
    assert (
        violations(
            text,
            canary=CANARY,
            allowed_names=allowed,
            known_names=[],
            allowed_values=allowed_values,
        )
        == []
    )


def cards_by_slug(*numbers: int) -> dict[str, object]:
    return {f"p-{n}": card(n, 1000 * n) for n in numbers}


def test_unknown_inactive_and_over_budget_products_are_dropped() -> None:
    live = cards_by_slug(1, 2)
    shown = [card(1, 1000), card(2, 2000), card(3, 3000)]  # p-3 is not in the live results
    kept = grounded_cards(shown, live, budget_cents=None)  # type: ignore[arg-type]
    assert [c.slug for c in kept] == ["p-1", "p-2"]
    within = grounded_cards(shown, live, budget_cents=1500)  # type: ignore[arg-type]
    assert [c.slug for c in within] == ["p-1"]


def test_cards_are_re_read_from_the_live_results_never_from_the_copy() -> None:
    live = {"p-1": card(1, 1000)}
    stale = card(1, 999_999)  # a copy with a different price (as a model might claim)
    assert grounded_cards([stale], live, None)[0].price_cents == 1000  # type: ignore[arg-type]
    wrong_id = card(7, 1000).model_copy(update={"slug": "p-1"})
    assert grounded_cards([wrong_id], live, None) == []  # type: ignore[arg-type]
