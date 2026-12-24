"""The price limits the shopper wrote, in integer cents.

A limit is read from an amount with a money marker ("$", "dollars", "grand") or next to a budget
word. A number before a physical unit is a quantity, never money. When the message is clearly
about money but no amount can be read safely, `problem` says why: the assistant then asks instead
of recommending.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.modules.ai.intent import MAX_BUDGET_CENTS
from app.modules.ai.wording import mask, prepare

Problem = Literal["currency", "amount"]

PHYSICAL_UNITS = (
    r"(?:gb|tb|mb|kb|hz|khz|mhz|ghz|mt/s|mb/s|mbps|mp|mah|wh|ms|dpi|ppi|kg|kgs|g|kilos?|lb|lbs"
    r"|oz|pounds?|cm|mm|m|km|in|inch|inches|ft|feet|hours?|hrs?|h|mins?|minutes?|seconds?|secs?|w"
    r"|watts?|v|volts?|a|amps?|fps|nits|cores?|threads?|ports?|nodes?|years?|days?|weeks?|months?"
    r"|people|persons?|stars?|%|\")"
)
UNIT_AFTER = re.compile(rf"[ -]?{PHYSICAL_UNITS}(?![a-z0-9])")
AMOUNT = re.compile(
    r"(?<![a-z0-9.,])(?P<pre>(?:us ?)?\$ ?|usd ?)?(?P<num>\d[\d.,]{0,14}(?<![.,]))"
    r"(?P<scale> ?k\b| ?grand\b)?(?P<post> ?(?:dollars?|bucks|usd)\b|\$)?(?![a-z0-9])"
)
NUMBER_FORMAT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?")
FOREIGN = re.compile(r"[€£¥₹]|\b(?:euros?|eur|gbp|sterling|quid|yen|rupees?|chf|cad|aud)\b")
_ARTICLE = r"(?: ?[:=]| (?:is|of|about|around|roughly|like|only|just|a|an|the|my|to))*"
# cue directly before an amount
NEGATED = (
    r"(?:no|not|never|nothing|without|won't|can't|cannot|don't|shouldn't|mustn't)(?: \w+){0,3}?"
    r" (?:over|above|more than|higher than|exceed(?:ing)?|beyond|past)"
)
MAX_BEFORE = re.compile(
    rf"\b(?:{NEGATED}|under|below|less than|cheaper than|lower than|less expensive than|up to"
    r"|upto|max|maximum|within|budget|limit|ceiling|cap|at most|around|about|roughly|spend|afford"
    r"|stretch to|go up to|go to|top out at"
    rf"|pay|no more than){_ARTICLE} ?$"
)
MIN_BEFORE = re.compile(
    r"\b(?:(?:no|not|nothing)(?: \w+)?? (?:under|below|less than|cheaper than)"
    r"|at least|over|above|more than|from|starting at|starting from|min|minimum|no less than"
    rf"|not less than|pricier than|more expensive than){_ARTICLE} ?$"
)
MAX_AFTER = re.compile(
    r" ?,? ?(?:(?:or (?:less|under|below|cheaper|lower))|max(?:imum)?|tops|at (?:the )?most"
    r"|budget|limit|to spend|to work with"
    r"|is (?:my|the) (?:absolute )?(?:budget|limit|max(?:imum)?|ceiling|cap|most))\b"
)
MIN_AFTER = re.compile(r" ?(?:(?:or|and) (?:more|up|above|over|higher)\b|\+|minimum\b|at least\b)")
# A bare number is read as money only when nothing follows it that it could be counting.
CLAUSE_END = re.compile(r" ?(?:$|[.,;!?|]|(?:but|and|please|only|total|or so)\b)")
FOR_BEFORE = re.compile(r"\bfor (?:about |around )?$")
# a number right after one of these counts that property: "dpi over 10000", "refresh of at least"
SPEC_BEFORE = re.compile(
    r"\b(?:ram|memory|storage|ssd|capacity|battery|mah|screen|display|refresh(?: rate)?|dpi"
    r"|sensitivity|speed|brightness|resolution|rpm)(?: of| is| ?:)?"
    r"(?: (?:at least|over|above|more than|min(?:imum)?(?: of)?|from))? ?$"
)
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


@dataclass(frozen=True, slots=True)
class _Amount:
    match: re.Match[str]
    cents: int
    marked: bool  # carries a currency marker or "grand"


def _amounts(text: str) -> tuple[list[_Amount], bool]:
    """Readable amounts, and whether a money amount could not be read."""
    found: list[_Amount] = []
    unreadable = False
    for match in AMOUNT.finditer(text):
        scale = (match["scale"] or "").strip()
        marked = bool(match["pre"] or match["post"]) or scale == "grand"
        if not marked and UNIT_AFTER.match(text, match.end()):
            continue
        raw = match["num"]
        if not NUMBER_FORMAT.fullmatch(raw) or re.match(r" \d{3}\b", text[match.end("num") :]):
            unreadable = (
                unreadable or marked or bool(MAX_BEFORE.search(text[: match.start()][-40:]))
            )
            continue
        dollars, _, fraction = raw.replace(",", "").partition(".")
        cents = int(dollars) * 100 + int(fraction.ljust(2, "0")[:2] or 0)
        cents *= 1000 if scale else 1
        if not 0 < cents <= MAX_BUDGET_CENTS:
            unreadable = unreadable or marked
            continue
        found.append(_Amount(match, cents, marked))
    return found, unreadable


def _cue_span(text: str, amount: _Amount, cue: re.Pattern[str]) -> tuple[int, int] | None:
    start = max(0, amount.match.start() - 48)
    found = cue.search(text[start : amount.match.start()])
    return (start + found.start(), amount.match.end()) if found else None


def _bare_price(text: str, amount: _Amount) -> bool:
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
        written = [m.match.span() for m in _amounts(text)[0]]
        return Budget(problem="currency", spans=(*written, foreign.span()))
    amounts, unreadable = _amounts(text)
    highs: list[tuple[int, int]] = []  # (tier, cents); lower tier wins, first of a tier wins
    lows: list[tuple[int, int]] = []
    spans: list[tuple[int, int]] = []
    skip = False
    for index, amount in enumerate(amounts):
        if skip:
            skip = False
            continue
        end = amount.match.end()
        if RELATIVE.match(text, end) and amount.marked:  # "$100 more": relative to what?
            unreadable = True
            continue
        following = amounts[index + 1] if index + 1 < len(amounts) else None
        lead = _cue_span(text, amount, RANGE_LEAD)
        if (
            following is not None
            and RANGE_JOIN.fullmatch(text[end : following.match.start()])
            and (amount.marked or following.marked or lead)
        ):
            low, high = sorted((amount.cents, following.cents))
            if following.match["scale"] and not amount.match["scale"] and amount.cents < 10_000:
                low, high = amount.cents * 1000, following.cents  # "1 to 2 grand"
            lows.append((0, low))
            highs.append((0, high))
            spans.append((lead[0] if lead else amount.match.start(), following.match.end()))
            skip = True
            continue
        above, below = _cue_span(text, amount, MIN_BEFORE), _cue_span(text, amount, MAX_BEFORE)
        after_min, after_max = MIN_AFTER.match(text, end), MAX_AFTER.match(text, end)
        if below and (not above or below[0] <= above[0]):  # "no more than" beats "more than"
            highs.append((0 if amount.marked else 2, amount.cents))
            spans.append((below[0], after_max.end() if after_max else end))
        elif above or after_min:
            if amount.marked or _bare_price(text, amount):  # "at least 8" counts other things
                lows.append((0, amount.cents))
                spans.append((above[0] if above else amount.match.start(), end))
        elif after_max:
            highs.append((0 if amount.marked else 2, amount.cents))
            spans.append((amount.match.start(), after_max.end()))
        elif amount.marked:
            highs.append((1, amount.cents))
            spans.append(amount.match.span())
        elif (  # "a laptop for 1500", or a number alone answering "what is your budget?"
            _bare_price(text, amount)
            and amount.cents // 100 not in NOT_A_PRICE
            and (FOR_BEFORE.search(text[: amount.match.start()]) or ONLY_A_NUMBER.fullmatch(text))
        ):
            highs.append((2, amount.cents))
            spans.append(amount.match.span())
    maximum = min(highs, key=lambda h: h[0])[1] if highs else None
    minimum = lows[0][1] if lows else None
    problem: Problem | None = None
    if maximum is None and minimum is None:
        vague = VAGUE.search(text)
        money = MONEY_WORD.search(text)
        if unreadable or (vague and not UNIT_AFTER.match(text, vague.end())) or money:
            problem = "amount"
    return Budget(maximum, minimum, problem, tuple(spans))


def without_budget(text: str, budget: Budget) -> str:
    return mask(text, budget.spans)
