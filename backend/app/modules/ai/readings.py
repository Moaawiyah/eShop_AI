"""What each amount of a message says: a maximum, a minimum, or something to ask about."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.modules.ai.amounts import Amount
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
    MODEL_BEFORE,
    REJECTED_AFTER,
    SPEC_BEFORE,
)

ONLY_A_NUMBER = re.compile(r"\W*(?:(?:about|around|maybe|say) )?[\d,]+(?:\.\d\d)?\W*")
NOT_A_PRICE = frozenset({720, 1080, 1440, 2160, *range(2020, 2036)})  # resolutions, years
MIN_BARE_CENTS = 10_000
K_RESOLUTIONS = frozenset({200_000, 400_000, 500_000, 800_000})  # 2k, 4k, 5k, 8k
_DASHES = ("-", "\u2013", "\u2014")
NUMBER_AFTER = re.compile(r"[ /-]\d{3,}\b")
NUMBER_BEFORE = re.compile(r"(?<![$\d])\d{3,}[ /-]$")
RELATIVE = re.compile(r" ?(?:more|less|extra|cheaper|off)\b(?! than)")
RANGE_JOIN = re.compile(r" ?(?:-|\u2013|\u2014|to|and) ?")
RANGE_AFTER = re.compile(r" (?:price )?range\b")
RANGE_LEAD = re.compile(r"\b(?:between|from|range(?: of)?|priced?|thinking|spend(?:ing)?) ?$")


def _possible(amount: Amount) -> bool:
    return amount.cents >= MIN_BARE_CENTS and amount.cents // 100 not in NOT_A_PRICE


def price_like(text: str, amount: Amount) -> bool:
    """A marked amount, or a bare number that no specification, model, year or resolution
    explains (a number with a unit is not an amount at all)."""
    if amount.marked:
        return True
    before = text[max(0, amount.match.start() - 48) : amount.match.start()]
    if amount.match["scale"] and amount.cents in K_RESOLUTIONS:  # "a 4k monitor"
        return bool(COMPARATIVE.search(before) or MAX_BEFORE.search(before))
    group = NUMBER_AFTER.match(text, amount.match.end()) or NUMBER_BEFORE.search(before)
    if group:  # "555 1234": a phone or order number
        return False
    return _possible(amount) and not (SPEC_BEFORE.search(before) or MODEL_BEFORE.search(before))


def _cue_span(text: str, amount: Amount, cue: re.Pattern[str]) -> tuple[int, int] | None:
    start = max(0, amount.match.start() - 48)
    found = cue.search(text[start : amount.match.start()])
    return (start + found.start(), amount.match.end()) if found else None


@dataclass(frozen=True, slots=True)
class Reading:
    """What one amount says: an upper or lower limit, or something only the shopper can settle."""

    side: Literal["max", "min", "direction", "unclear"]
    span: tuple[int, int]
    cued: bool = True  # tied to a budget word or comparative; a bare amount yields to these


def _comparative(text: str, amount: Amount) -> Reading | None:
    """A comparative directly before the amount, reversed by a negation."""
    start = max(0, amount.match.start() - 48)
    found = COMPARATIVE.search(text[start : amount.match.start()])
    if found is None:
        return None
    cue, end = start + found.start(), amount.match.end()
    tone, begins = polarity(text, cue)
    span = (min(begins, cue), end)
    if found["symbol"] and not amount.marked and amount.cents < 1000:
        return None  # "i <3 laptops"
    counted = found["symbol"] or tone is not Polarity.PLAIN
    if counted and not amount.marked and SPEC_BEFORE.search(text[: span[0]]):
        return None  # "refresh not above 144", "dpi > 16000"
    if tone is Polarity.UNCLEAR or REJECTED_AFTER.match(text, end):
        return Reading("direction", span)
    upward = bool(found["up"] or found["gt"])
    if upward == (tone is Polarity.NEGATED):
        return Reading("max", span)
    if amount.marked or _bare_price(text, amount):
        return Reading("min", span)
    return None  # "over 8 of them" counts other things


def _cue_word(text: str, amount: Amount) -> Reading | None:
    """A budget word before the amount ("at least", "up to") or after it ("or less")."""
    end = amount.match.end()
    above, below = _cue_span(text, amount, MIN_BEFORE), _cue_span(text, amount, MAX_BEFORE)
    after_min, after_max = MIN_AFTER.match(text, end), MAX_AFTER.match(text, end)
    if below and (not above or below[0] < above[0]):  # "starting around" is not "around"
        span = (below[0], after_max.end() if after_max else end)
        return Reading("direction" if REJECTED_AFTER.match(text, end) else "max", span)
    if above or after_min:
        cue = above[0] if above else amount.match.start()
        span = (cue, after_min.end() if after_min else end)
        if polarity(text, cue)[0] is not Polarity.PLAIN:  # "not at least", "no $900 or more"
            return Reading("direction", span)
        if not amount.marked and amount.cents // 100 in NOT_A_PRICE:
            return None  # "a tv from 2025"
        usable = amount.marked or _bare_price(text, amount)  # "at least 8" counts other things
        usable = usable or (bool(after_min) and _possible(amount))  # "1500+ laptops"
        return Reading("min", span) if usable else None
    if after_max:
        span = (amount.match.start(), after_max.end())
        unclear = polarity(text, amount.match.start())[0] is not Polarity.PLAIN
        return Reading("direction" if unclear else "max", span)
    return None


def _means(text: str, amount: Amount) -> Reading | None:
    """A marked amount, "a laptop for 1500", "I have 900", or a number answering the question."""
    if amount.marked:
        if (
            REJECTED_AFTER.match(text, amount.match.end())  # "$1200 is too much"
            or polarity(text, amount.match.start())[0] is Polarity.NEGATED  # "not $1200"
        ):
            return None
        return Reading("max", amount.match.span(), cued=False)
    if amount.cents < MIN_BARE_CENTS or amount.cents // 100 in NOT_A_PRICE:
        return None
    cue = MEANS_BEFORE.search(text[: amount.match.start()])
    if cue is None and not amount.match["ish"] and not ONLY_A_NUMBER.fullmatch(text):
        return None
    end = amount.match.end()
    if amount.match["ish"]:  # "900ish"
        return Reading("max", amount.match.span(), cued=False)
    mid_with = cue is not None and cue["with"] is not None and cue.start() > 0
    if mid_with and CLAUSE_END.match(text, end):  # "a monitor with 144": money or a property?
        return Reading("unclear", amount.match.span())
    if _bare_price(text, amount) or (cue and MEANS_AFTER.match(text, end)):
        return Reading("max", amount.match.span(), cued=False)
    if cue and cue["have"]:  # their money or a number of things: ask
        return Reading("unclear", amount.match.span())
    return None


def _range(
    text: str, amount: Amount, following: Amount | None
) -> tuple[int, int, tuple[int, int], bool] | None:
    """(low, high, span, unclear) when the two amounts are the ends of one range."""
    lead = _cue_span(text, amount, RANGE_LEAD)
    end = amount.match.end()
    if following is None or not RANGE_JOIN.fullmatch(text[end : following.match.start()]):
        return None
    named = RANGE_AFTER.match(text, following.match.end())  # "in the 500-900 range"
    dashed = text[end : following.match.start()].strip() in _DASHES and all(
        _possible(a) for a in (amount, following)
    )
    if not (amount.marked or following.marked or lead or named or dashed):
        return None
    low, high = sorted((amount.cents, following.cents))
    if following.match["scale"] and not amount.match["scale"] and amount.cents < 10_000:
        low, high = amount.cents * 1000, following.cents  # "1 to 2 grand"
    start = lead[0] if lead else amount.match.start()
    unclear = polarity(text, start)[0] is not Polarity.PLAIN
    stop = named.end() if named else following.match.end()
    return low, high, (start, stop), unclear


def _bare_price(text: str, amount: Amount) -> bool:
    """An unmarked number large enough to be a price, with nothing after it to count."""
    return (
        amount.cents >= MIN_BARE_CENTS
        and CLAUSE_END.match(text, amount.match.end()) is not None
        and SPEC_BEFORE.search(text[: amount.match.start()]) is None
    )


def read_amounts(text: str, amounts: list[Amount]) -> tuple[list[tuple[int, Reading]], bool]:
    """(cents, what it says) for each amount, and whether one was only relative."""
    found: list[tuple[int, Reading]] = []
    relative = skip = False
    for index, amount in enumerate(amounts):
        if skip:
            skip = False
            continue
        if RELATIVE.match(text, amount.match.end()) and amount.marked:  # "$100 more"
            relative = True
            continue
        following = amounts[index + 1] if index + 1 < len(amounts) else None
        if pair := _range(text, amount, following):
            low, high, span, unclear = pair
            if unclear:
                found.append((low, Reading("unclear", span)))
            else:
                found += [(low, Reading("min", span)), (high, Reading("max", span))]
            skip = True
            continue
        reading = _comparative(text, amount)
        if reading is None and not COMPARATIVE.search(text[: amount.match.start()][-48:]):
            reading = _cue_word(text, amount) or _means(text, amount)
        if reading is not None:
            found.append((amount.cents, reading))
    return found, relative
