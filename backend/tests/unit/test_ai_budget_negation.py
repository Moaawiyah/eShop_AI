"""Negated price comparatives (finding m6-02): "not more than" is a maximum, never a minimum.

The table is generated: every negation with every comparative, with and without "$"."""

from __future__ import annotations

import itertools

import pytest

from app.modules.ai import requirements, resolve
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.budget import read_budget
from tests.unit.assistant_fakes import Chat

NEGATIONS = (
    "no", "not", "nothing", "none", "never", "isn't", "isn\u2019t", "isnt", "doesn't",
    "doesn\u2019t", "wouldn't", "wouldn\u2019t", "ain't", "ain\u2019t", "aint", "don't",
    "can't", "cannot", "won't", "shouldn't", "without", "not any", "nothing that is",
    "rather not", "rather not go", "avoid", "neither", "nor", "not anything",
    "i don't want anything", "never ever", "that is not", "exclude", "skip", "stay away from",
    "rule out",
)  # fmt: skip
UPPER = (
    "more than", "over", "above", "higher than", "greater than", "pricier than", "dearer than",
    "costlier than", "more expensive than", "more costly than", "exceeding", "beyond", "past",
    "in excess of", ">", ">=", "\u2265",
)  # fmt: skip
LOWER = (
    "less than", "under", "below", "cheaper than", "lower than", "less expensive than",
    "<", "<=", "\u2264", "=<",
)  # fmt: skip
TABLE = list(itertools.product(NEGATIONS, UPPER + LOWER, ("$900", "900")))


def limits(text: str) -> tuple[int | None, int | None, str | None]:
    found = read_budget(text)
    return found.max_cents, found.min_cents, found.problem


@pytest.mark.parametrize(("negation", "comparative", "amount"), TABLE)
def test_a_negated_comparative_reverses(negation: str, comparative: str, amount: str) -> None:
    text = f"laptop {negation} {comparative} {amount}"
    expected = (90_000, None) if comparative in UPPER else (None, 90_000)
    assert limits(text) == (*expected, None), text


BETWEEN = ("", "a ", "want to spend ", "a laptop ", "refurbished ones ", "a Dell, ", "windows and ")


def test_a_negated_upper_bound_is_never_a_minimum_alone() -> None:
    """The invariant: no negated upper bound yields a minimum without a maximum."""
    wrong = []
    for negation, between, comparative in itertools.product(NEGATIONS, BETWEEN, UPPER):
        if "," in between:  # another clause: the negation ends there
            continue
        for tail in ("", " for work", " please"):
            text = f"{negation} {between}{comparative} $900{tail}"
            found = read_budget(text)
            if found.max_cents is None and found.min_cents is not None:
                wrong.append(text)
    assert wrong == []


@pytest.mark.parametrize(
    ("text", "maximum", "minimum"),
    [
        ("laptop not more expensive than $900", 90_000, None),
        ("laptop no pricier than 900", 90_000, None),
        ("nothing pricier than $900", 90_000, None),
        ("laptop that isn't more than $900", 90_000, None),
        ("I don't want a laptop more expensive than $900", 90_000, None),
        ("laptop < 900", 90_000, None),
        ("laptop<$900", 90_000, None),
        ("laptop > 900", None, 90_000),
        ("I have 900 for a laptop", 90_000, None),
        ("I've got 900 to buy a laptop", 90_000, None),
        ("with 900, a laptop", 90_000, None),
        ("i can't find anything under $900", 90_000, None),
        ("thanks. More than $900", None, 90_000),
        ("I want more than a $900 laptop", None, 90_000),
        ("laptop without windows under $900", 90_000, None),
        ("a laptop that is not too heavy under $900", 90_000, None),
        ("why not something under $900", 90_000, None),
        ("don't you have anything under $900?", 90_000, None),
        ("no less than 16GB RAM under $900", 90_000, None),
        ("not under $500 and not over $900", 90_000, 50_000),
        ("neither over $900 nor under $500", 90_000, 50_000),
        ("8 cores, not more than 2 kg", None, None),
        ("laptop with no less than 16GB RAM", None, None),
        ("monitor refresh not above 144hz", None, None),
        ("monitor refresh not above 144", None, None),
        ("a mouse with dpi not over 16000", None, None),
        ("not more than that", None, None),
        ("cheaper", None, None),
        ("i have 2 laptops", None, None),
        ("i <3 laptops", None, None),
        ("no, under $500", 50_000, None),
        ("no. Over $500", None, 50_000),
        ("anything but over $900", 90_000, None),
    ],
)
def test_wording(text: str, maximum: int | None, minimum: int | None) -> None:
    assert limits(text) == (maximum, minimum, None)


@pytest.mark.parametrize(
    "text",
    [
        "no refurbished ones over $900",
        "not a Dell over $900",
        "nothing, and I mean nothing, over $900",
        "i don't want nothing over $900",
        "not never over $900",
        "not a Dell, more than $900",
        "laptops over $900 are too expensive",
        "more than $900 is not an option",
        "no laptops $900 or more",
        "nothing between $500 and $900",
        "not more than $800-$900",
        "nothing over $900 or under $500",
        "over $500 but no refurbished ones over $900",
        "i've got 900 reasons to upgrade",
        "a monitor with 144",
        "over $900 is out",
        "too expensive over $900",
        "without windows over $900",
    ],
)
def test_what_is_unclear_is_asked(text: str) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents) == (None, None)
    assert found.problem in ("amount", "direction")


SPECS = [
    AttributeInfo(key="weight_kg", name="Weight", data_type="numeric", unit="kg"),
    AttributeInfo(key="refresh_hz", name="Refresh rate", data_type="numeric", unit="Hz"),
    AttributeInfo(key="screen_in", name="Screen size", data_type="numeric", unit="in"),
]


@pytest.mark.parametrize(
    ("text", "key", "minimum", "maximum"),
    [
        ("not more than 2 kg", "weight_kg", None, 2),
        ("nothing over 2 kg", "weight_kg", None, 2),
        ("it doesn't weigh more than 2 kg", "weight_kg", None, 2),
        ("refresh not above 144hz", "refresh_hz", None, 144),
        ("nothing smaller than 27 inch", "screen_in", 27, None),
        ("not under 144 hz", "refresh_hz", 144, None),
        ("no less than 144 hz", "refresh_hz", 144, None),
    ],
)
def test_negated_specification_bounds(
    text: str, key: str, minimum: float | None, maximum: float | None
) -> None:
    found = {c.key: c for c in requirements.derive(text, SPECS)}
    assert (found[key].minimum, found[key].maximum) == (minimum, maximum)


@pytest.mark.parametrize("text", ["no dell over 15 inch", "over 2 kg is too heavy"])
def test_an_unclear_specification_bound_is_not_applied(text: str) -> None:
    assert requirements.derive(text, SPECS) == []


def test_not_cheaper_is_not_a_request_for_cheaper_ones() -> None:
    assert not resolve.wants_cheaper("nothing cheaper please")
    assert not resolve.wants_cheaper("i don't want anything cheaper")
    assert resolve.wants_cheaper("isn't there anything cheaper?")
    assert resolve.wants_cheaper("not that one, a cheaper one")


def test_conversation_no_product_above_a_negated_limit_is_shown() -> None:
    for wording in ("laptop not more expensive than $900", "nothing pricier than 900, a laptop"):
        turn = Chat().say(wording)
        assert turn.shown, wording
        assert max(p.price_cents for p in turn.shown) <= 90_000, wording


def test_conversation_nothing_below_a_minimum_is_shown() -> None:
    chat = Chat()
    for wording in ("a laptop, nothing under $900", "not more than that"):
        turn = chat.say(wording)
        assert turn.shown, wording
        assert min(p.price_cents for p in turn.shown) >= 90_000, wording
