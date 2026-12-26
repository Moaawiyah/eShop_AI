"""The price limits the shopper wrote, in integer cents.

Every amount that can be a price ends in one of three ways: applied; asked about; or left out,
only when it is an earlier or someone else's price and another amount was applied.

The harm of a wrong reading is not symmetric: a wrong minimum shows only dearer products. A
maximum is applied unless its clause speaks against it; a minimum outside one range expression
also needs the whole message to be a plain request (`understood`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from app.modules.ai.amounts import UNIT_AFTER, Amount, amounts_in
from app.modules.ai.readings import RELATIVE, Reading, price_like, read_amounts
from app.modules.ai.understood import read_clauses
from app.modules.ai.wording import mask, prepare

Problem = Literal["currency", "amount", "direction"]
EITHER = re.compile(r" ?(?:or|/) ?(?:a |an |maybe )?")
MAX_AMOUNTS = 8  # more money amounts than this are asked about, which also bounds the work

FOREIGN = re.compile(r"[€£¥₹]|\b(?:euros?|eur|gbp|sterling|quid|yen|rupees?|chf|cad|aud)\b")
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
    ask_cents: int | None = None  # "direction": the amount that is the most or the least
    unwished: bool = False  # asked because the words around the amount are not a wish
    doubted_cents: int | None = None  # the lowest amount asked about that may be a maximum
    again: bool = False  # the question of the last turn, still open


def _limit(readings: list[tuple[int, Reading]], side: str) -> tuple[int | None, bool]:
    """The one limit of a side, and whether two different ones compete for it."""
    found = [(c, r) for c, r in readings if r.side == side]
    cued = [c for c, r in found if r.cued]
    values = set(cued or [c for c, _ in found])
    return (values.pop(), False) if len(values) == 1 else (None, bool(values))


def _alternatives(text: str, amounts: list[Amount], spans: list[tuple[int, int]]) -> set[int]:
    """Where the amounts of "200 or 300" start: neither is a limit, unless one reading covers
    both."""
    found: set[int] = set()
    for first, second in pairwise(amounts):
        start, end = first.match.start(), second.match.end()
        if EITHER.fullmatch(text[first.match.end() : second.match.start()]) and not any(
            a <= start and end <= b for a, b in spans
        ):
            found |= {start, second.match.start()}
    return found


@dataclass(frozen=True, slots=True)
class _Sorted:
    applied: list[tuple[int, Reading]]
    doubts: list[tuple[int, Reading | None]]
    unwished: bool  # a doubt is there because of the words around it


def _sort(text: str, amounts: list[Amount], readings: list[tuple[int, Reading]]) -> _Sorted:
    """Each price-like amount: applied, or in doubt. Earlier prices are left out last."""
    numbers = [a.match.span() for a in amounts]
    parts = read_clauses(text, numbers)
    against = [part[2] for part in parts]
    plain = [part[3] for part in parts]
    past = [part[4] for part in parts]
    spans = [r.span for _, r in readings]
    applied: list[tuple[int, Reading]] = []
    priced = [
        a for a in amounts if price_like(text, a) or any(x <= a.match.start() < y for x, y in spans)
    ]
    either = _alternatives(text, priced, spans)
    minima: list[tuple[int, Reading, int]] = []  # not one end of a range
    doubts: list[tuple[int, Reading | None, int]] = []
    for amount in amounts:
        at = amount.match.start()
        here = next((i for i, (a, b, *_) in enumerate(parts) if a <= at < b), 0)
        found = next(
            ((c, r) for c, r in readings if c == amount.cents and r.span[0] <= at < r.span[1]),
            None,
        )
        if at in either:
            doubts.append((amount.cents, None, here))
            continue
        if found is None:
            if price_like(text, amount):
                doubts.append((amount.cents, None, here))
            continue
        cents, reading = found
        if reading.side not in ("max", "min") or against[here]:
            doubts.append((cents, reading, here))
        elif reading.side == "min" and spans.count(reading.span) == 1:
            minima.append((cents, reading, here))
        else:
            applied.append((cents, reading))
    # nothing else in the message may turn a lone minimum round, save an earlier price
    understood = all(
        (plain_one and not refuses) or earlier for _, _, _, plain_one, earlier, refuses in parts
    )
    for cents, reading, here in minima:
        if understood and not past[here]:
            applied.append((cents, reading))
        else:
            doubts.append((cents, reading, here))
    left = [(c, r, here) for c, r, here in doubts if not (applied and past[here])]
    unwished = any(against[here] or not plain[here] for _, _, here in left)
    return _Sorted(applied, [(c, r) for c, r, _ in left], unwished)


def read_budget(text: str) -> Budget:
    """`text` is the shopper's message, raw or already prepared (preparing is idempotent)."""
    text = prepare(text)
    amounts, unreadable = amounts_in(text)
    if (foreign := FOREIGN.search(text)) and re.search(r"\d", text):
        written = [m.match.span() for m in amounts[:MAX_AMOUNTS]]
        return Budget(problem="currency", spans=(*written, foreign.span()))
    if len(amounts) > MAX_AMOUNTS:
        return Budget(problem="amount")
    readings, relative = read_amounts(text, amounts)
    if relative:
        amounts = [a for a in amounts if not RELATIVE.match(text, a.match.end())]
    sorted_ = _sort(text, amounts, readings)
    priced = [a.match.span() for a in amounts if price_like(text, a)]
    spans = tuple(dict.fromkeys([*(r.span for _, r in readings), *priced]))
    if sorted_.doubts:  # never keep half of what was meant
        cents, reading = sorted_.doubts[0]
        alone = (
            len(amounts) == 1 and not unreadable and (reading is None or reading.side != "unclear")
        )
        return Budget(
            problem="direction" if alone else "amount",
            spans=spans,
            ask_cents=cents if alone else None,
            unwished=sorted_.unwished,
            doubted_cents=min(
                (c for c, r in sorted_.doubts if r is None or r.side != "min"), default=None
            ),
        )
    maximum, two_maxima = _limit(sorted_.applied, "max")
    minimum, two_minima = _limit(sorted_.applied, "min")
    if two_maxima or two_minima:
        return Budget(problem="amount", spans=spans)
    problem: Problem | None = None
    if maximum is None and minimum is None:
        vague = VAGUE.search(text)
        money = MONEY_WORD.search(text)
        if unreadable or relative or (vague and not UNIT_AFTER.match(text, vague.end())) or money:
            problem = "amount"
    return Budget(maximum, minimum, problem, spans)


def without_budget(text: str, budget: Budget) -> str:
    return mask(text, budget.spans)
