"""SHOP-067: the price question stays open until it is answered, and a limit already set is not
lost to a remark. Real understanding and search nodes over the demo dataset (assistant_fakes)."""

from __future__ import annotations

import pytest

from app.modules.ai import templates
from app.modules.ai.state import StoredIntent

from .assistant_fakes import Chat, Turn

QUESTION = "a laptop, over $900? no thanks"


def _open() -> Chat:
    chat = Chat()
    asked = chat.say(QUESTION)
    assert "from that amount, or at any price" in (asked.question or "")
    assert not asked.shown
    return chat


def _limits(turn: Turn) -> tuple[int | None, int | None]:
    return turn.state.get("budget_cents"), turn.state.get("min_budget_cents")


@pytest.mark.parametrize(
    "answer",
    [
        "the most", "Most please", "the most I want to spend", "maximum of course", "max",
        "no more than that", "at most", "most i can pay", "it's my limit", "900", "900 max",
    ],
)  # fmt: skip
def test_answers_that_mean_the_most(answer: str) -> None:
    turn = _open().say(answer)
    assert (turn.question, _limits(turn), turn.notices) == (None, (90_000, None), "")
    assert turn.shown
    assert max(p.price_cents for p in turn.shown) <= 90_000


@pytest.mark.parametrize("answer", ["least", "the least", "at least", "from", "minimum"])
def test_answers_that_mean_the_least(answer: str) -> None:
    turn = _open().say(answer)
    assert (turn.question, _limits(turn)) == (None, (None, 90_000))
    assert turn.shown
    assert min(p.price_cents for p in turn.shown) >= 90_000


@pytest.mark.parametrize("answer", ["any", "any price", "it doesn't matter"])
def test_any_price_closes_the_question(answer: str) -> None:
    turn = _open().say(answer)
    assert (turn.question, _limits(turn), bool(turn.shown)) == (None, (None, None), True)


def test_nothing_is_shown_while_the_question_is_open() -> None:
    chat = _open()
    for reply in ("yes", "neither", "I don't know", "whatever"):
        turn = chat.say(reply)
        assert turn.question == templates.ASK_DIRECTION_AGAIN, reply
        assert not turn.shown
    turn = chat.say("the most")
    assert _limits(turn) == (90_000, None)


def test_a_new_subject_without_a_price_says_that_none_is_applied() -> None:
    turn = _open().say("just show me laptops")
    assert turn.shown
    assert turn.notices == templates.NO_LIMIT_NOTICE


@pytest.mark.parametrize(
    "remark",
    ["everything is over 1000", "why are the laptops over 1000", "all of them are over 1000"],
)
def test_a_complaint_keeps_the_limit_and_says_so(remark: str) -> None:
    chat = Chat()
    chat.say("laptop under 700")
    turn = chat.say(remark)
    assert (turn.question, _limits(turn)) == (None, (70_000, None))
    assert templates.KEPT_LIMIT_NOTICE in turn.notices
    assert "$" not in turn.notices  # AC-041: no amount in the new notice


@pytest.mark.parametrize("remark", ["this is way over 1000", "all of them are over 1000"])
def test_a_complaint_without_a_limit_is_asked(remark: str) -> None:
    chat = Chat()
    chat.say("laptop")
    turn = chat.say(remark)
    assert "or at any price" in (turn.question or "")
    assert not turn.shown


def test_a_new_minimum_does_not_drop_the_maximum_silently() -> None:
    chat = Chat()
    chat.say("laptop under 700")
    asked = chat.say("laptop over 1000")
    assert "from that amount, or at any price" in (asked.question or "")
    assert _limits(asked) == (70_000, None)
    answered = chat.say("from")
    assert _limits(answered) == (None, 100_000)


@pytest.mark.parametrize(
    ("text", "limits"),
    [
        ("actually over 1200", (None, 120_000)),
        ("over 1200 instead", (None, 120_000)),
        ("between 1200 and 1500", (150_000, 120_000)),
    ],
)
def test_an_explicit_replacement_is_applied(text: str, limits: tuple[int, int]) -> None:
    chat = Chat()
    chat.say("laptop under 900")
    assert _limits(chat.say(text)) == limits


def test_a_stored_record_has_the_new_field_only_while_a_question_is_open() -> None:
    """Code from before the field rejects unknown fields, so records without an open question
    must not carry it."""
    chat = Chat()
    chat.say("laptop under 700")
    stored = chat.conversation.last_intent
    assert stored is not None
    assert "asked_price_cents" not in stored.model_dump_json()
    chat.say("laptop over 1000")
    asked = chat.conversation.last_intent
    assert asked is not None
    assert '"asked_price_cents":100000' in asked.model_dump_json()
    assert StoredIntent.model_validate_json(asked.model_dump_json()) == asked


@pytest.mark.parametrize(
    "text",
    [
        "I was wondering if you have any under $900", "my wife wants one under $900",
        "my dad has a budget of $900", "find one under $900 that is fast enough for school",
        "got anything good enough for students under $900?", "my company covers up to $900",
        "my old one died so it has to be under $900", "got $900 to spend", "my budget is $900",
        "I had another think, under $900", "is there one under $900 that won't break",
        "I need one under $900 because my old one died",
    ],
)  # fmt: skip
def test_a_lower_maximum_replaces_the_stored_one(text: str) -> None:
    chat = Chat()
    chat.say("laptops under $1500")
    turn = chat.say(text)
    assert (turn.question, _limits(turn)) == (None, (90_000, None))
    assert turn.shown
    assert max(p.price_cents for p in turn.shown) <= 90_000


@pytest.mark.parametrize(
    "text",
    [
        "I don't trust laptops under $900", "a friend said $900 is the right price",
        "my old $900 laptop was nice", "stuff under $900 never lasts",
    ],
)  # fmt: skip
def test_a_doubtful_lower_amount_is_asked_about_not_dropped(text: str) -> None:
    """Keeping $1500 here could show products over a budget the shopper just wrote."""
    chat = Chat()
    chat.say("laptops under $1500")
    turn = chat.say(text)
    assert (bool(turn.question), bool(turn.shown)) == (True, False)


@pytest.mark.parametrize("text", ["everything is over $1000", "these are all over $1600"])
def test_a_complaint_still_keeps_the_limit(text: str) -> None:
    chat = Chat()
    chat.say("laptops under $1500")
    turn = chat.say(text)
    assert (turn.question, _limits(turn)) == (None, (150_000, None))
