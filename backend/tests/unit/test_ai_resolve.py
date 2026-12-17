"""Understanding the shopper's own words: budgets, attributes, follow-ups, categories."""

from __future__ import annotations

import pytest

from app.modules.ai import resolve
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.state import ShownRef


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("laptop under $1,500", 150_000),
        ("laptop under 1500", 150_000),
        ("a phone below $799.99", 79_999),
        ("about $1.5k", 150_000),
        ("1200 dollars", 120_000),
        ("my budget is 900", 90_000),
        ("max 2k", 200_000),
        ("up to $50", 5_000),
        ("laptop with 16 GB RAM", None),
        ("monitor under 27 inch", None),
        ("under 16 gb", None),
        ("no numbers here", None),
        ("$0", None),
        ("I have $5000 but want under $1000", 100_000),
        ("maybe $2,000 but max $1,500", 150_000),
        ("between $500 and $900", 50_000),
    ],
)
def test_budget_is_read_from_the_shoppers_words(text: str, cents: int | None) -> None:
    assert resolve.money_cents(text) == cents


def test_attribute_hints_from_ram_and_storage_sizes() -> None:
    hints = resolve.attribute_hints("a laptop with 16 GB RAM and 1 TB SSD")
    assert [(h.key, h.minimum) for h in hints] == [("ram_gb", 16.0), ("storage_gb", 1000.0)]
    assert resolve.attribute_hints("a nice laptop") == []


@pytest.mark.parametrize(
    ("text", "refinement"),
    [
        ("cheaper please", True),
        ("with more RAM", True),
        ("what about Dell", True),
        ("I need a laptop under $900", False),
    ],
)
def test_refinements_are_recognised(text: str, refinement: bool) -> None:
    assert resolve.is_refinement(text) is refinement


def test_more_ram_steps_to_the_next_standard_size() -> None:
    assert resolve.raise_minimum("more ram", [])[0].minimum == 16.0
    previous = [AttributeConstraint(key="ram_gb", minimum=16)]
    assert resolve.raise_minimum("with more RAM", previous)[0].minimum == 32.0
    assert resolve.raise_minimum("more storage", [])[0].key == "storage_gb"
    assert resolve.raise_minimum("nothing", previous) == []


def test_merge_attributes_later_wins_and_is_capped() -> None:
    a = AttributeConstraint(key="ram_gb", minimum=8)
    b = AttributeConstraint(key="ram_gb", minimum=16)
    extra = [AttributeConstraint(key=f"k{i}", minimum=1) for i in range(5)]
    assert resolve.merge_attributes([a], [b]) == [b]
    assert len(resolve.merge_attributes(extra)) == 3


def shown(count: int) -> list[ShownRef]:
    return [
        ShownRef(product_id=i, slug=f"p-{i}", name=f"P {i}", price_cents=100) for i in range(count)
    ]


@pytest.mark.parametrize(
    ("text", "slugs"),
    [
        ("compare the first two", ["p-0", "p-1"]),
        ("compare the first three", ["p-0", "p-1", "p-2"]),
        ("compare the second and the third", ["p-1", "p-2"]),
        ("compare them", ["p-0", "p-1", "p-2"]),
        ("tell me about both", ["p-0", "p-1", "p-2"]),
        ("compare the fifth one", []),
        ("compare something else", []),
    ],
)
def test_references_to_the_previous_answer(text: str, slugs: list[str]) -> None:
    assert [s.slug for s in resolve.referenced(text, shown(3))] == slugs


CATEGORIES = [
    ("laptops-computers", "Laptops & Computers"),
    ("laptops", "Laptops"),
    ("gaming-laptops", "Gaming Laptops"),
    ("smartphones", "Smartphones"),
    ("headphones", "Headphones"),
]


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("I need a laptop for video editing", "laptops"),
        ("a gaming laptop please", "gaming-laptops"),
        ("good headphones", "headphones"),
        ("a smartphone with a good camera", "smartphones"),
        ("something for my kitchen", None),
    ],
)
def test_the_most_specific_category_named_is_inferred(text: str, slug: str | None) -> None:
    assert resolve.infer_category(text, CATEGORIES) == slug


ALIAS_CATEGORIES = [
    *CATEGORIES,
    ("tvs", "TVs"),
    ("storage", "Storage"),
    ("ssds", "SSDs"),
    ("chargers", "Chargers"),
    ("earbuds", "Earbuds"),
    ("desktop-computers", "Desktop Computers"),
]


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("a notebook for school", "laptops"),  # alias fills in when no category is named
        ("gaming notebook", "gaming-laptops"),  # composes with the category words
        ("my first cellphone", "smartphones"),
        ("a tv for gaming", "tvs"),
        ("flash storage drive", "ssds"),  # a phrase alias beats the broader literal "storage"
        ("phone charger", "chargers"),  # a single-word alias never overrides a named category
        ("earphones please", "earbuds"),
        ("something for my kitchen", None),
    ],
)
def test_glossary_aliases_complete_the_category_inference(text: str, slug: str | None) -> None:
    assert resolve.infer_category(text, ALIAS_CATEGORIES) == slug


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("a wall charger to power up my laptop", "chargers"),
        ("a power bank for my phone", "smartphones"),  # no head category here: the next part counts
        ("I want to buy a laptop with 16 GB", "laptops"),
        ("headphones for the gym, wireless", "headphones"),
        ("something to listen to music in bed", None),
    ],
)
def test_the_head_noun_is_the_first_part_that_names_a_category(text: str, slug: str | None) -> None:
    assert resolve.head_category(text, ALIAS_CATEGORIES) == slug


PARENTS = {"laptops": "laptops-computers", "gaming-laptops": "laptops", "chargers": None}


@pytest.mark.parametrize(
    ("proposed", "head", "chosen"),
    [
        (None, None, None),
        ("laptops", None, "laptops"),  # no head noun: keep the proposal
        (None, "chargers", "chargers"),
        ("laptops", "chargers", "chargers"),  # unrelated: the head noun wins
        ("gaming-laptops", "laptops", "gaming-laptops"),  # the proposal is more specific
        ("laptops", "gaming-laptops", "gaming-laptops"),  # the head noun is more specific
        ("laptops", "laptops", "laptops"),
    ],
)
def test_a_proposal_is_replaced_only_by_an_unrelated_or_more_specific_head_noun(
    proposed: str | None, head: str | None, chosen: str | None
) -> None:
    assert resolve.choose_category(proposed, head, PARENTS) == chosen


def test_brands_must_be_named_by_the_shopper() -> None:
    assert resolve.brands_in_text(["vexel", "lumora"], "a Vexel laptop") == ["vexel"]
    assert resolve.brands_in_text(["acme"], "a laptop") == []
    assert resolve.brands_in_text(["lumora-labs"], "anything from Lumora Labs") == ["lumora-labs"]


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("Lightweight laptop under 1.3 kg and under $2,000", 200_000),
        ("laptop under 1.3 kg", None),
        ("a laptop under 2 lbs under $1,500", 150_000),
        ("phone under 150 g and under 900 dollars", 90_000),
        ("monitor under 27 inch, budget $400", 40_000),
        ("laptop under 14 in and under 1200", 120_000),
        ("battery over 10 hours, up to $800", 80_000),
        ("under 65 w charger under 50 usd", 5_000),
        ("a screen under 60 cm", None),
        ("laptop under 2.5 kg", None),
        ("under 1,5 kg", None),
        ("keyboard under 100", 10_000),
        ("a tv up to 55 inches or $700", 70_000),
    ],
)
def test_physical_units_are_never_money_and_currency_marked_amounts_win(
    text: str, cents: int | None
) -> None:
    assert resolve.money_cents(text) == cents
