"""Price reading over generated wordings (finding m6-02, PR 192 review).

Two invariants: never the opposite direction, and never a limit from someone else's or an
earlier amount. Asking is always safe."""

from __future__ import annotations

import itertools
from collections.abc import Iterator

import pytest

from app.modules.ai import negation, requirements, resolve
from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.budget import MAX_AMOUNTS, read_budget
from tests.unit.assistant_fakes import Chat
from tests.unit.budget_phrases import PHRASES

UPPER = ("over", "above", "more than", "more then", "pricier than", "higher than", ">")
LOWER = ("under", "below", "less than", "cheaper than", "cheeper than", "sub", "<")
AMOUNTS = ("$900", "900", "900 dollars", "nine hundred dollars")
# frame -> what "{c} {a}" means in it: its own direction, the other one, or only a question
FRAMES: dict[str, str] = {
    # statements and requests
    "a laptop {c} {a}": "same", "show me laptops {c} {a}": "same",
    "I want something {c} {a}": "same", "{c} {a} please": "same",
    # polite negative questions are requests
    "can't you show me a laptop {c} {a}?": "same", "couldn't you show me laptops {c} {a}?": "same",
    "won't you show me something {c} {a}?": "same", "wouldn't anything {c} {a} do?": "same",
    "isn't there a laptop {c} {a}": "same", "is there nothing {c} {a}?": "same",
    "do you have nothing {c} {a}?": "same", "why can't you show me one {c} {a}": "same",
    # negation and removal
    "nothing {c} {a}": "other", "don't show me anything {c} {a}": "other",
    "hide anything {c} {a}": "other", "filter out anything {c} {a}": "other",
    "remove everything {c} {a}": "other", "ignore laptops {c} {a}": "other",
    "keep it from going {c} {a}": "other", "stop at anything {c} {a}": "other",
    # conditionals and reactions said afterwards
    "if it's {c} {a} I won't buy it": "other", "{c} {a}? no thanks": "other",
    "anything {c} {a}, forget it": "other", "the moment it goes {c} {a} I'm out": "other",
}  # fmt: skip


def limits(text: str) -> tuple[int | None, int | None]:
    found = read_budget(text)
    return found.max_cents, found.min_cents


def generated() -> Iterator[tuple[str, tuple[int | None, int | None]]]:
    for (frame, meaning), word, amount in itertools.product(FRAMES.items(), UPPER + LOWER, AMOUNTS):
        is_maximum = (word in LOWER) == (meaning == "same")
        yield (
            frame.format(c=word, a=amount),
            (90_000, None) if is_maximum else (None, 90_000),
        )


def test_no_generated_wording_is_read_in_the_opposite_direction() -> None:
    wrong = []
    for text, expected in generated():
        got = limits(text)
        if got not in (expected, (None, None)):
            wrong.append((text, got))
    assert wrong == []


def test_plain_statements_and_polite_questions_are_applied_not_asked() -> None:
    requests = {f for f, meaning in list(FRAMES.items())[:12] if meaning == "same"}
    asked = [
        frame.format(c=word, a="$900")
        for frame in requests
        for word in ("under", "below", "less than")
        if limits(frame.format(c=word, a="$900")) != (90_000, None)
    ]
    assert asked == []


OTHERS = (
    "my friend spent $1200", "I paid $1200 last time", "my old laptop cost $1200",
    "I saw one for $1200 which is too expensive", "$1200 is too much", "not $1200",
)  # fmt: skip
OWN = (
    "but my budget is 900", "now max 900", "I want something under $900", "keep it under 900",
    "I can go up to $900", "more like $900",
)  # fmt: skip


@pytest.mark.parametrize(("other", "own"), list(itertools.product(OTHERS, OWN)))
def test_someone_elses_or_an_earlier_amount_is_never_the_limit(other: str, own: str) -> None:
    assert limits(f"{other}, {own}") in ((90_000, None), (None, None))


Expected = tuple[object, ...]
ASKED = {  # meant as written, but asked rather than applied; anything else must be applied
    "I'm too broke for anything over $900", "anything over $900, forget it",
    "if it's over $900 I won't buy it", "over $900? no thanks", "anything over $900 is too much",
    "over $900 is out of the question", "anything over my $900 budget is a no",
    "I'd rather die than pay more than $900", "the moment it goes over $900 I'm out",
    "shoudnt be over $900",
    "I saw one for $1200 which is too expensive, can you do 900?",
}  # fmt: skip


@pytest.mark.parametrize(("text", "expected"), PHRASES)
def test_the_reviewers_phrases(text: str, expected: Expected) -> None:
    kind, *values = expected
    cents = [int(str(v)) * 100 for v in values]
    wanted = {
        "max": lambda: (cents[0], None), "min": lambda: (None, cents[0]),
        "range": lambda: (cents[1], cents[0]), "none": lambda: (None, None),
        "ask": lambda: (None, None),
    }[str(kind)]()  # fmt: skip
    if text in ASKED:
        assert (limits(text), read_budget(text).problem is not None) == ((None, None), True)
    else:
        assert limits(text) == wanted
        assert (read_budget(text).problem is not None) == (kind == "ask")


@pytest.mark.parametrize(
    "text",
    [
        "no Apple under $900", "not a Chromebook under $900",
        "I don't care about brand as long as it's under $900", "I'm not a gamer so under $900",
        "don't wanna go over $900", "no way im paying more than $900", "under$900",
        "no way i'm paying more than $900", "no way I\u2019m paying more than $900",
        "there's no way i'd spend over $900", "I've no wish to pay more than $900",
        "something sub 900", "laptop 900ish", "cheeper than 900", "Is there nothing under $900?",
        "can't you show me something under $900?", "Hide anything above $900",
    ],
)  # fmt: skip
def test_clear_messages_are_not_asked_about(text: str) -> None:
    assert limits(text) == (90_000, None)


@pytest.mark.parametrize(
    "text",
    [
        "I'm not interested in anything under $900", "not keen on anything under $900",
        "don't bother with anything under $900", "I'm not after anything under $900",
        "I'm done with laptops under $900", "no point showing me under $900",
        "anything under $900 won't do", "under $900 won't cut it",
        "laptops under $900 are not what I want", "under $900 are rubbish",
        "don't limit it to under $900", "not limited to under $900",
        "no need to stay under $900", "budget isn't capped at $900", "$900 is not my max",
        "between $500 and $900 is too low",
    ],
)  # fmt: skip
def test_a_rejected_or_lifted_maximum_is_never_applied(text: str) -> None:
    assert read_budget(text).max_cents is None


@pytest.mark.parametrize(
    "text",
    [
        "the old one was $300, budget $900", "a laptop under $900 would be great",
        "under $900 do you have any?", "under $900 is fine", "nothing over my limit of 900",
    ],
)  # fmt: skip
def test_a_plain_maximum_beside_those_is_applied(text: str) -> None:
    assert limits(text) == (90_000, None)


KILOS = [AttributeInfo(key="weight_kg", name="Weight", data_type="numeric", unit="kg")]


@pytest.mark.parametrize(
    ("text", "maximum"),
    [
        ("can't you show me a laptop under 2 kg?", 2.0), ("is there nothing under 2 kg?", 2.0),
        ("hide anything over 2 kg", 2.0), ("over 2 kg? no thanks", None),
        ("if it's over 2 kg I won't buy it", None),
    ],
)  # fmt: skip
def test_specification_bounds_follow_the_same_rule(text: str, maximum: float | None) -> None:
    found = requirements.derive(text, KILOS)
    assert [(c.minimum, c.maximum) for c in found] == ([(None, maximum)] if maximum else [])


@pytest.mark.parametrize(
    ("text", "hinted"),
    [
        ("no refurbished ones over 16 gb ram", False), ("not more than 16 gb ram", False),
        ("a laptop with 16 gb ram", True), ("at least 16 gb ram", True),
    ],
)  # fmt: skip
def test_a_negated_size_is_no_trusted_minimum(text: str, hinted: bool) -> None:
    assert bool(resolve.attribute_hints(text)) is hinted


@pytest.mark.parametrize(
    "text", ["can't you show me something cheaper?", "is there nothing cheaper?"]
)
def test_a_polite_question_still_asks_for_cheaper_ones(text: str) -> None:
    assert resolve.wants_cheaper(text)


def test_a_double_negation_is_asked() -> None:
    """Without the double-negation rule the last "nothing under" would read as a minimum."""
    found = read_budget("surely there isn't nothing under $900")
    assert (found.max_cents, found.min_cents, found.problem) == (None, None, "direction")


def test_the_work_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    real = negation.polarity
    monkeypatch.setattr(
        "app.modules.ai.readings.polarity", lambda *a: (calls.append(1), real(*a))[1]
    )
    found = read_budget("< 1 " * 1000)
    assert (found.problem, len(calls)) == ("amount", 0)
    read_budget("< 100 " * MAX_AMOUNTS)
    assert len(calls) <= 2 * MAX_AMOUNTS
    text = "no " + "x" * 3000 + " under $900"  # only the last characters are examined
    assert negation.polarity(text, len(text) - 10)[0] is negation.polarity(text[-600:], 590)[0]


def test_the_question_takes_a_short_answer() -> None:
    for answer, side in (("most", "max"), ("the least", "min"), ("under", "max"), ("900", "max")):
        chat = Chat()
        asked = chat.say("a laptop, over $900? no thanks")
        assert "from that amount, or at any price" in (asked.question or "")
        turn = chat.say(answer)
        assert (turn.question, bool(turn.shown)) == (None, True), answer
        prices = [p.price_cents for p in turn.shown]
        assert (max(prices) <= 90_000) if side == "max" else (min(prices) >= 90_000), answer
        assert turn.notices == "", answer


@pytest.mark.parametrize(
    "text",
    [
        "am I going to have to spend more than $900?",
        "do I need to pay over $900 for a good laptop?",
        "would I have to go above $900 for a laptop",
        "do good laptops have to cost more than $900?",
    ],
)
def test_asking_whether_one_must_pay_more_is_no_minimum(text: str) -> None:
    found = read_budget(text)
    assert (found.max_cents, found.min_cents, found.problem) == (None, None, "direction")


@pytest.mark.parametrize("text", ["I need a laptop over $900", "I want to spend more than $900"])
def test_a_plain_wish_stays_a_minimum(text: str) -> None:
    assert read_budget(text).min_cents == 90_000
