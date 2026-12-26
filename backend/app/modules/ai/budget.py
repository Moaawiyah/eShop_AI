"""The price limits the shopper wrote, in integer cents.

A limit is read from an amount with a money marker ("$", "dollars", "grand") or next to a budget
word or comparative; a negation reverses the comparative (`negation`). A number before a physical
unit is a quantity, never money. When the message is clearly about money but no limit can be read
safely, `problem` says why and the assistant asks instead of recommending.

The harm of a wrong reading is not symmetric: a wrong minimum shows only dearer products. A
minimum with no maximum beside it is therefore applied only when the whole message is understood
(`understood`); else the question is whether the amount is the most or the least.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.modules.ai.amounts import UNIT_AFTER, amounts_in
from app.modules.ai.readings import Reading, read_amounts
from app.modules.ai.understood import understood
from app.modules.ai.wording import mask, prepare

Problem = Literal["currency", "amount", "direction"]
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


def _limit(readings: list[tuple[int, Reading]], side: str) -> tuple[int | None, bool]:
    """The one limit of a side, and whether two different ones compete for it."""
    found = [(c, r) for c, r in readings if r.side == side]
    cued = [c for c, r in found if r.cued]
    values = set(cued or [c for c, _ in found])
    return (values.pop(), False) if len(values) == 1 else (None, bool(values))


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
    spans = tuple(dict.fromkeys(r.span for _, r in readings))
    unclear = [(c, r) for c, r in readings if r.side in ("direction", "unclear")]
    if unclear:  # never keep half of what was meant
        cents, reading = unclear[0]
        if reading.side == "direction" and len(amounts) == 1:
            return Budget(problem="direction", spans=spans, ask_cents=cents)
        return Budget(problem="amount", spans=spans)
    maximum, two_maxima = _limit(readings, "max")
    minimum, two_minima = _limit(readings, "min")
    if two_maxima or two_minima:
        return Budget(problem="amount", spans=spans)
    if minimum is not None and maximum is None and not understood(text, spans):
        return Budget(problem="direction", spans=spans, ask_cents=minimum)
    problem: Problem | None = None
    if maximum is None and minimum is None:
        vague = VAGUE.search(text)
        money = MONEY_WORD.search(text)
        if unreadable or relative or (vague and not UNIT_AFTER.match(text, vague.end())) or money:
            problem = "amount"
    return Budget(maximum, minimum, problem, spans)


def without_budget(text: str, budget: Budget) -> str:
    return mask(text, budget.spans)
