"""The price limits the shopper wrote, in integer cents.

A limit is read from an amount with a money marker ("$", "dollars", "grand") or next to a budget
word or comparative; a negation reverses the comparative (`negation`). A number before a physical
unit is a quantity, never money. When the message is clearly about money but no limit can be read
safely (an unreadable amount, an unclear negation), `problem` says why: the assistant then asks
instead of recommending.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.modules.ai.amounts import UNIT_AFTER, Amount, amounts_in
from app.modules.ai.negation import Polarity, polarity
from app.modules.ai.price_cues import (
    CLAUSE_END,
    COMPARATIVE,
    MAX_AFTER,
    MAX_BEFORE,
    MEANS_AFTER,
    MEANS_BEFORE,
    MIN_AFTER,
    MIN_BEFORE,
    REJECTED_AFTER,
    SPEC_BEFORE,
)
from app.modules.ai.wording import mask, prepare

Problem = Literal["currency", "amount"]

FOREIGN = re.compile(r"[€£¥₹]|\b(?:euros?|eur|gbp|sterling|quid|yen|rupees?|chf|cad|aud)\b")
ONLY_A_NUMBER = re.compile(r"\W*(?:(?:about|around|maybe|say) )?[\d,]+(?:\.\d\d)?\W*")
NOT_A_PRICE = frozenset({720, 1080, 1440, 2160, *range(2020, 2036)})  # resolutions, years
MIN_BARE_CENTS = 10_000
RELATIVE = re.compile(r" ?(?:more|less|extra|cheaper|off)\b(?! than)")
RANGE_JOIN = re.compile(r" ?(?:-|\u2013|\u2014|to|and) ?")
RANGE_LEAD = re.compile(r"\b(?:between|from|range(?: of)?|priced?) ?$")
VAGUE = re.compile(
    r"\b(?:(?:a )?(?:few|couple(?: of)?|several) (?:hundreds?|thousands?|grand)|hundreds|thousands"
    r"|(?:low|mid|high)[ -](?:hundreds|thousands))\b"
)
MONEY_WORD = re.compile(
    r"\$|\b(?:dollars?|bucks|usd)\b|\b(?:budget|limit|spend|price)(?: is| of)? ?\d"
)


@dataclass(frozen=True, slots=True)
class Budget:
    max_cents: int | None = None
    min_cents: int | None = None
    problem: Problem | None = None
    spans: tuple[tuple[int, int], ...] = ()


def _cue_span(text: str, amount: Amount, cue: re.Pattern[str]) -> tuple[int, int] | None:
    start = max(0, amount.match.start() - 48)
    found = cue.search(text[start : amount.match.start()])
    return (start + found.start(), amount.match.end()) if found else None


@dataclass(frozen=True, slots=True)
class _Reading:
    """What one amount says: an upper or lower limit, or something only the shopper can settle."""

    side: Literal["max", "min", "unclear"]
    span: tuple[int, int]
    tier: int = 0  # of an upper limit: a lower tier wins


def _comparative(text: str, amount: Amount) -> _Reading | None:
    """A comparative directly before the amount, reversed by a negation."""
    start = max(0, amount.match.start() - 48)
    found = COMPARATIVE.search(text[start : amount.match.start()])
    if found is None:
        return None
    cue, end = start + found.start(), amount.match.end()
    tone, begins = polarity(text, cue)
    span = (min(begins, cue), end)
    if found["symbol"] and not amount.marked and amount.cents < MIN_BARE_CENTS:
        return None  # "i <3 laptops"
    counted = found["symbol"] or tone is not Polarity.PLAIN
    if counted and not amount.marked and SPEC_BEFORE.search(text[: span[0]]):
        return None  # "refresh not above 144", "dpi > 16000"
    if tone is Polarity.UNCLEAR or REJECTED_AFTER.match(text, end):
        return _Reading("unclear", span)
    upward = bool(found["up"] or found["gt"])
    lower = upward != (tone is Polarity.NEGATED)
    if not lower:
        return _Reading("max", span, 0 if amount.marked else 2)
    if amount.marked or _bare_price(text, amount):
        return _Reading("min", span)
    return None  # "over 8 of them" counts other things


def _cue_word(text: str, amount: Amount) -> _Reading | None:
    """A budget word before the amount ("at least", "up to") or after it ("or less")."""
    end, tier = amount.match.end(), 0 if amount.marked else 2
    above, below = _cue_span(text, amount, MIN_BEFORE), _cue_span(text, amount, MAX_BEFORE)
    after_min, after_max = MIN_AFTER.match(text, end), MAX_AFTER.match(text, end)
    if below and (not above or below[0] <= above[0]):
        return _Reading("max", (below[0], after_max.end() if after_max else end), tier)
    if above or after_min:
        cue = above[0] if above else amount.match.start()
        if polarity(text, cue)[0] is not Polarity.PLAIN:  # "not at least", "no $900 or more"
            return _Reading("unclear", (cue, end))
        usable = amount.marked or _bare_price(text, amount)  # "at least 8" counts other things
        return _Reading("min", (cue, end)) if usable else None
    if after_max:
        if polarity(text, amount.match.start())[0] is not Polarity.PLAIN:
            return _Reading("unclear", (amount.match.start(), after_max.end()))
        return _Reading("max", (amount.match.start(), after_max.end()), tier)
    return None


def _means(text: str, amount: Amount) -> _Reading | None:
    """A marked amount, "a laptop for 1500", "I have 900", or a number answering the question."""
    if amount.marked:
        return _Reading("max", amount.match.span(), 1)
    if amount.cents < MIN_BARE_CENTS or amount.cents // 100 in NOT_A_PRICE:
        return None
    cue = MEANS_BEFORE.search(text[: amount.match.start()])
    if cue is None and not ONLY_A_NUMBER.fullmatch(text):
        return None
    end = amount.match.end()
    mid_with = cue is not None and cue["with"] is not None and cue.start() > 0
    if mid_with and CLAUSE_END.match(text, end):  # "a monitor with 144": money or a property?
        return _Reading("unclear", amount.match.span())
    if _bare_price(text, amount) or (cue and MEANS_AFTER.match(text, end)):
        return _Reading("max", amount.match.span(), 2)
    if cue and cue["have"]:  # their money or a number of things: ask
        return _Reading("unclear", amount.match.span())
    return None


def _range(
    text: str, amount: Amount, following: Amount | None
) -> tuple[int, int, tuple[int, int], bool] | None:
    """(low, high, span, unclear) when the two amounts are the ends of one range."""
    lead = _cue_span(text, amount, RANGE_LEAD)
    end = amount.match.end()
    if (
        following is None
        or not RANGE_JOIN.fullmatch(text[end : following.match.start()])
        or not (amount.marked or following.marked or lead)
    ):
        return None
    low, high = sorted((amount.cents, following.cents))
    if following.match["scale"] and not amount.match["scale"] and amount.cents < 10_000:
        low, high = amount.cents * 1000, following.cents  # "1 to 2 grand"
    start = lead[0] if lead else amount.match.start()
    unclear = polarity(text, start)[0] is not Polarity.PLAIN
    return low, high, (start, following.match.end()), unclear


def _bare_price(text: str, amount: Amount) -> bool:
    """An unmarked number large enough to be a price, with nothing after it to count."""
    return (
        amount.cents >= MIN_BARE_CENTS
        and CLAUSE_END.match(text, amount.match.end()) is not None
        and SPEC_BEFORE.search(text[: amount.match.start()]) is None
    )


def read_budget(text: str) -> Budget:
    """`text` is the shopper's message, raw or already prepared (preparing is idempotent)."""
    text = prepare(text)
    if (foreign := FOREIGN.search(text)) and re.search(r"\d", text):
        written = [m.match.span() for m in amounts_in(text)[0]]
        return Budget(problem="currency", spans=(*written, foreign.span()))
    amounts, unreadable = amounts_in(text)
    readings: list[tuple[int, _Reading]] = []  # (cents, what it says)
    skip = False
    for index, amount in enumerate(amounts):
        if skip:
            skip = False
            continue
        if RELATIVE.match(text, amount.match.end()) and amount.marked:  # "$100 more"
            unreadable = True
            continue
        following = amounts[index + 1] if index + 1 < len(amounts) else None
        if found := _range(text, amount, following):
            low, high, span, unclear = found
            if unclear:
                readings.append((low, _Reading("unclear", span)))
            else:
                readings += [(low, _Reading("min", span)), (high, _Reading("max", span))]
            skip = True
            continue
        reading = _comparative(text, amount)
        if reading is None and not COMPARATIVE.search(text[: amount.match.start()][-48:]):
            reading = _cue_word(text, amount) or _means(text, amount)
        if reading is not None:
            readings.append((amount.cents, reading))
    spans = tuple(dict.fromkeys(r.span for _, r in readings))
    if any(r.side == "unclear" for _, r in readings):  # never keep half of what was meant
        return Budget(problem="amount", spans=spans)
    highs = sorted(((r.tier, c) for c, r in readings if r.side == "max"), key=lambda h: h[0])
    maximum = highs[0][1] if highs else None
    minimum = next((c for c, r in readings if r.side == "min"), None)
    problem: Problem | None = None
    if maximum is None and minimum is None:
        vague = VAGUE.search(text)
        money = MONEY_WORD.search(text)
        if unreadable or (vague and not UNIT_AFTER.match(text, vague.end())) or money:
            problem = "amount"
    return Budget(maximum, minimum, problem, spans)


def without_budget(text: str, budget: Budget) -> str:
    return mask(text, budget.spans)
