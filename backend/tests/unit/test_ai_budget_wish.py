"""SHOP-067: every price in a message is applied, asked about, or left out only as an earlier or
someone else's price beside an applied one. Never silently dropped."""

from __future__ import annotations

import random
import string

import pytest

from app.modules.ai import resolve
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.budget import read_budget
from app.modules.ai.requirements import derive

from .budget_phrases_two import CLEAR_WISHES, NOT_A_WISH, OTHER, WISHES


def _cents(dollars: int | str | None) -> int | None:
    return dollars * 100 if isinstance(dollars, int) else None


@pytest.mark.parametrize(("text", "maximum", "minimum"), CLEAR_WISHES + OTHER)
def test_no_phrase_is_read_wrongly(text: str, maximum: object, minimum: object) -> None:
    found = read_budget(text)
    if found.problem:
        assert (found.max_cents, found.min_cents) == (None, None)
        return
    assert maximum != "ASK", found
    if "over 50 would be weird" in text:  # under $100 and no comparative that reads: no price
        maximum = None
    assert (found.max_cents, found.min_cents) == (_cents(maximum), _cents(minimum))


def test_clear_wishes_are_rarely_asked_about() -> None:
    asked = [text for text, _, _ in CLEAR_WISHES if read_budget(text).problem]
    assert len(asked) <= 0.2 * len(CLEAR_WISHES), asked


@pytest.mark.parametrize("text", NOT_A_WISH)
def test_what_is_not_a_wish_is_asked(text: str) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, bool(found.problem)) == (None, None, True)


@pytest.mark.parametrize(("text", "maximum", "minimum"), WISHES)
def test_wishes_and_ranges_are_applied(text: str, maximum: int | None, minimum: int | None) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, found.problem) == (
        _cents(maximum),
        _cents(minimum),
        None,
    )


CUES = ["", "under", "over", "more than", "less than", "at least", "not over", "up to", "$"]
WORDS = "is was cost costs think friend never seems really laptop phone my the a i want".split()  # noqa: SIM905
SHAPES = [
    "{w} {cue} {n}",
    "{cue} {n} {w}",
    "{w} {w2} {cue} {n} {w3}",
    "laptop {cue} {n} {w} {w2}",
    "{w} laptop, {cue} {n}. {w2}",
]


def _word(rng: random.Random) -> str:
    if rng.random() < 0.5:
        return rng.choice(WORDS)
    return "q" + "".join(rng.choices(string.ascii_lowercase, k=rng.randint(4, 8)))


def test_an_amount_is_never_silently_dropped() -> None:
    rng = random.Random(20261226)  # noqa: S311 - a fixed, repeatable case set
    for _ in range(4000):
        amount = rng.randrange(150, 2000, 50)
        text = rng.choice(SHAPES).format(
            w=_word(rng), w2=_word(rng), w3=_word(rng), cue=rng.choice(CUES), n=amount
        )
        found = read_budget(text)
        assert found.problem or amount * 100 in (found.max_cents, found.min_cents), text


@pytest.mark.parametrize(
    "text",
    [
        "over 900 please no", "over 900, not interested", "over 900. never",
        "laptops over 900, no way", "over 900 and i'm out",
    ],
)  # fmt: skip
def test_a_refusal_after_the_amount_never_gives_a_minimum(text: str) -> None:
    assert read_budget(text).min_cents is None


def test_stop_showing_reverses() -> None:
    assert read_budget("stop showing me laptops over 900").max_cents == 90_000


@pytest.mark.parametrize(
    "text",
    [
        "a laptop, 8gb ram is not enough",
        "no laptops with 8gb ram",
        "I don't want 8gb ram",
        "a laptop, less than 16gb won't do",
        "less than 16gb ram won't do",
    ],
)
def test_a_rejected_size_is_no_bound_in_the_wrong_direction(text: str) -> None:
    ram = [AttributeInfo(key="ram_gb", name="RAM", data_type="numeric", unit="GB")]
    assert derive(text, ram) == []
    assert resolve.attribute_hints(text) == []


@pytest.mark.parametrize("text", ["show me the 900 dollar one", "what about the one for $849"])
def test_a_shown_product_named_by_its_price_is_no_limit(text: str) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, bool(found.problem)) == (None, None, True)
