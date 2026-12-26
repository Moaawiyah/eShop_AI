"""What the words around an amount say: whether to believe it.

The two limits are not symmetric, because a wrong minimum shows only dearer products.

* A maximum is applied unless its clause carries evidence against a wish (`_AGAINST`, by reason).
* A minimum also needs every clause to be `plain`: made of words a request is made of. Anything
  else, including anything not thought of, is asked about."""

from __future__ import annotations

import re

from app.modules.ai.brands import OTHER_BRANDS, PRODUCT_LINES
from app.modules.ai.leftovers import USES
from app.modules.ai.negation import LINKING, NEGATOR
from app.modules.ai.wording import mask

_AGAINST = (
    # past or owned
    r"\b(?:bought|paid|spent|got|(?:was|were)(?! (?:wondering|thinking|looking|hoping)\b)"
    r"|had(?! (?:a|another) (?:think|look)\b)|saw|returned|died|owned|broke|used to)\b",
    r"(?<!n't )(?<!not )\bcost me\b",  # "won't cost me over" is a wish
    r"\b(?:my|his|her|their) (?:old(?! (?:mum|mom|mother|dad|father))|last|previous|current)\b",
    r"\blast (?:year|month|week|time)\b",
    r"\b(?:(?:have|has) (?:a|an)|(?:my|his|her|their|your)) \$?\d(?![\d,]* ?(?:budget|limit|max))",
    # someone else's price; what they want or pay for is a wish
    r"\b(?:friends?|wife|husband|brother|sister|dad|mom|boss|company|work) "
    r"(?:said|says|(?:has|have)(?! (?:a |an )?(?:\w+ )?(?:budget|limit|max)))\b",
    # opinion or rejection of that price class
    r"\b(?:trust|believe in|hate[ds]|hate(?! to)|junk|garbage|useless|rubbish|waste)\b",
    r"\b(?:terrible|awful|sucks?|regret)\b",
    r"\b(?:never (?:last|been|had)|luck with|not a fan|(?:don't|doesn't|do not) (?:like|last))\b",
    r"(?:\d|\b(?:dollars|bucks|not|never|isn't|aren't)) enough\b",
    r"\b(?:won't do|better than|step up from|upgrade from|instead of|sick of|tired of)\b",
    r"\b(?:too many|no more (?:laptops|phones|tablets|monitors|headphones|tvs))\b|\d a lot\b",
    # the limit is lifted
    r"\b(?:no|not|isn't|don't|doesn't|won't)\b(?:(?!over|above|more|than)[^.,;!?]){0,30}"
    r"\b(?:stay|limit(?:ed)?|cap(?:ped)?|restrict(?:ed)?|stick)\b",
    # a shown product, named by its price
    r"\b(?:the|that) (?:one (?:for|at) \$?\d|\$?\d[\d,]* ?(?:dollars? )?one\b)",
)
AGAINST = re.compile("|".join(_AGAINST))
# the amount is the subject of what follows: "under $900 won't cut it", "under 500 are slow"
_JUDGED = re.compile(
    r" (?:(?:ones|laptops?|phones?|they|stuff) )?(?:is|are|was|were|will|won't|would|wouldn't"
    r"|don't|isn't|aren't|can't|never|always|breaks?|sounds?|seems?|feels?)\b"
    r"(?! (?:fine|ok|okay|good|great|perfect|ideal|enough|my|the)\b"
    r"| be (?:fine|ok|okay|good|great|nice|ideal|perfect)\b)"
)
_ASKING = re.compile(r"^\W*(?:which|what|is there|are there|do|does|can|could)\b")
# request shapes that would otherwise read as past, or not as plain
_FRAMES = re.compile(
    r"\b(?:(?:do you|have you|you) (?:have|got|sell|stock)|got (?:any|anything)"
    r""
    r"|(?:(?:i've|i have|i) |(?<![a-z] ))got(?= (?:\w+ )?\$?\d)"
    r"|i (?:only )?have(?= \$?\d)|(?:have|has) to"
    r"|i (?:was|am) (?:thinking|looking|hoping)|(?:is|are|isn't|aren't) there"
    r"|(?:can|can't|could|couldn't) you|could i (?:see|get|have)|why not|(?:haven't|havent) got"
    r"|(?<=[a-z] )that (?:is|are)|(?<![a-z] )got (?:a|an)\b|(?:what|which) has \w+ got"
    r"|(?:that|which|should|must) (?:not )?costs?"
    r"|(?:i'd|i would|would) like|(?:budget|limit|max|min) is"
    r"|(?:price )?(?:should|must|has to|needs to) (?:not )?be|is (?:fine|ok|okay))\b"
)
# for a minimum only: questions about prices, and a limit that holds only under a condition
_UNSURE = re.compile(
    r"\b(?:(?:do|does|should|would|must|will|am) (?:i|we)|only (?:if|for|when)|what about"
    r"|(?:can|could|may) (?:i|we)(?! (?:get|have|see)))\b"
)
# "over 900 please no", "over 900, not interested": a refusal a minimum must not survive
_ENDS_IN_NO = re.compile(r"\b(?:no|not|never|nah|nope|out)\W*$")
_REFUSAL = re.compile(r"\b(?:no|not|never|nah|nope|out|nothing|neither)\b|n't\b")
# for "rule (c)": whose clause may be left out when another amount was applied
_EARLIER = re.compile(
    r"\b(?:friends?|wife|husband|brother|sister|dad|mom|boss|neighbou?r|bought|paid|spent|got"
    r"|had|was|were|saw|(?:my|his|her|their) (?:old|last|previous)|last (?:year|month|time))\b"
)
_PRODUCTS = frozenset(
    "laptop notebook phone smartphone tablet monitor tv camera headphone earbud headset keyboard "  # noqa: SIM905
    "mouse speaker router ssd drive console charger watch smartwatch computer desktop".split()
)
# verbs and hedges of statements and questions, taken out of the linking words
_NOT_A_REQUEST = frozenset(
    "is are be been being was did does has have got gone went goes cost costing would could "  # noqa: SIM905
    "may might much way far".split()
)
# the words of a plain request, beside linking words, uses, products and well-known makers
_PLAIN = (
    (LINKING - _NOT_A_REQUEST)
    | USES
    | _PRODUCTS
    | frozenset(b.lower() for b in (*OTHER_BRANDS, *PRODUCT_LINES))
    | frozenset(
        "and or but so then also now actually instead please thanks hi hello ok okay find see "  # noqa: SIM905
        "get help need needs some there's what which new good great best nice more most less "
        "least over under above below from minimum maximum min max budget limit price priced "
        "upwards higher up range between only gift present not no nothing don't bigger starting "
        "start "
        "cheaper pricier expensive skip hide everything stuff worth say let's lets plus inch tvs "
        "bracket around north willing happy mind paying keyboards dont doesn't like guess um "
        "free shipping cheap won't wouldn't then ever lower greater dearer costlier costly "
        "exceed exceeding beyond past excess expensive".split()
    )
)
_NAME_BEFORE = frozenset(["", "a", "an", "the", "my", "any", "some", "show", "me", "find", "want"])
_CLAUSE_BREAK = re.compile(
    r"(?:[.!?;](?!\d)|,(?!\d)|\n| - |\bbut\b|\bso\b|\bbecause\b|\band (?=(?:i|now|we)\b))+"
)
Clause = tuple[int, int, bool, bool, bool, bool]


def _plain(rest: str) -> bool:
    """Is every word one a request is made of? A name before a product passes ("a vexel
    laptop"), as does what follows "for" ("for video editing")."""
    plain_rest = NEGATOR.sub(" ", re.sub(r"\b\d\w*", " ", rest))  # negation is read elsewhere
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", plain_rest)
    open_slot = 0
    for index, word in enumerate(words):
        before = words[index - 1] if index else ""
        named = {w.removesuffix("s") for w in words[index + 1 : index + 2]} & _PRODUCTS
        if word == "for":
            open_slot = 3
        elif word in _PLAIN or (len(word) > 2 and word.removesuffix("s") in _PLAIN):
            open_slot = 0 if word not in ("a", "an", "my", "the") else open_slot
        elif open_slot:
            open_slot -= 1
        elif not (named and before in _NAME_BEFORE):
            return False
    return True


def read_clauses(text: str, amounts: list[tuple[int, int]]) -> list[Clause]:
    """(start, end, against, plain, earlier, refuses) for each clause of the prepared `text`;
    `amounts` are where the numbers are. The text is rewritten once, so the work stays linear."""
    framed = _FRAMES.sub(lambda m: " " * len(m.group()), text)
    masked = mask(framed, amounts)
    breaks = [m.span() for m in _CLAUSE_BREAK.finditer(text)]
    found = []
    for start, end in zip(
        [0, *(b for _, b in breaks)], [*(a for a, _ in breaks), len(text)], strict=True
    ):
        if not text[start:end].strip():
            continue
        after = [b for a, b in amounts if start <= a < end]
        asking = _ASKING.search(text[start:end])
        judged = not asking and any(_JUDGED.match(text, b, end) for b in after)
        against = judged or AGAINST.search(framed, start, end) is not None
        rest = masked[start:end]
        plain = not _UNSURE.search(rest) and _plain(rest)
        if after:
            refuses = _ENDS_IN_NO.search(text, max(after), end) is not None
        else:
            answer = start == 0 and text[start:end].strip() in ("no", "nope")  # to a question
            refuses = not answer and _REFUSAL.search(text, start, end) is not None
        earlier = _EARLIER.search(framed, start, end) is not None
        found.append((start, end, against, plain, earlier, refuses))
    return found
