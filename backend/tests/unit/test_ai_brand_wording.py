"""Wordings left open after the brand review: a missing apostrophe, "don't include X", and words
that are not requirements."""

from __future__ import annotations

import pytest

from app.modules.ai import leftovers
from app.modules.ai.brand_answer import Answer, read_answer
from app.modules.ai.brands import read_brands

SOLD = [("vexel", "Vexel")]


@pytest.mark.parametrize("text", ["dont include it", "do not include it", "don't include it"])
def test_leaving_a_brand_out_is_understood_without_the_apostrophe(text: str) -> None:
    assert read_answer(text) is Answer.LEAVE_OUT


@pytest.mark.parametrize("text", ["don't include vexel", "do not include vexel laptops"])
def test_do_not_include_leaves_the_brand_out_without_asking(text: str) -> None:
    said = read_brands(text, SOLD)
    assert (said.exclude, said.unsure) == (("vexel",), ())


def test_include_alone_still_wants_the_brand() -> None:
    assert read_brands("include vexel", SOLD).exclude == ()


def test_conversation_words_are_not_reported_as_requirements() -> None:
    assert leftovers.unapplied_phrases("skip last saying") == []
