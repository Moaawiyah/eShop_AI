"""Which products a comparison names, and whether a search result is one of them (FR-AI-005,
FR-AI-007): a product is compared only when every word of its name phrase fits it, never just
because it is the closest hit. Words around the names ("which has the better battery") are not
names. Every expression has bounded repetition.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.modules.ai import leftovers
from app.modules.ai.fallback import PRODUCT_NOUNS
from app.modules.ai.tools.schemas import ProductCard
from app.modules.catalog import search_glossary

MAX_PHRASES = 8
MAX_LABEL = 60
_DELIMITER = (  # words that are in no product name, so a name ends before them
    r"vs\.?|versus|and|with|against|or|to|for|in|on|which|that|but|because|if|when|than|by"
    r"|regarding|so|i|i'm|me|is|are|should|can|could|would|will|help|please|thanks|cheers|hi|hello"
)
_AMOUNT = (
    r"(?:under|below|over|above|around|less than|more than|up to|budget (?:is|of)) {0,3}"
    r"\$?\d[\d,.]{0,12}|\$\d[\d,.]{0,12}|\d[\d,.]{0,12} ?(?:dollars|usd|bucks)"
)
SPLIT = re.compile(rf"(?i)(?<![\w-])(?:{_AMOUNT}|{_DELIMITER})(?![\w'-])|[,/&;:?!()\"]|\.(?=\s|$)")
NOISE = re.compile(r"\[[a-z ]{1,12}\]|(?i:https?://|www\.)\S{0,200}")
WORD = re.compile(r"[A-Za-z0-9][\w.'-]*")
EDGE = frozenset(  # trimmed from both ends of a phrase
    "the a an please pls thanks thank cheers my your our me of is are how does do can could you "  # noqa: SIM905
    "i i'm we want would like see compare comparing comparison difference differences between what "
    "what's whats better best and also too just tell show give".split()
)
VOCABULARY = frozenset(  # a phrase made only of these (and ordinary words) names nothing
    "it them they these those one ones two three four five six first second third fourth fifth "  # noqa: SIM905
    "sixth top last shown showed above previous results suggested recommended mentioned listed "
    "ram memory storage screen display battery life camera price prices weight performance speed "
    "size resolution refresh rate specs spec specifications features sound quality noise "
    "cancelling ports color colour design value terms faster lighter bigger smaller newer longer "
    "louder sharper mate similar else has have each side head differ main unsure choose decide "
    "pick explain detail details worth opinion advise student there".split()
)


def _words(part: str) -> list[str]:
    text = part.replace("\u2019", "'")
    words = [w.rstrip(".-'").removesuffix("'s") for w in WORD.findall(text)]
    while words and words[0].lower() in EDGE | VOCABULARY:  # no name starts with these
        del words[0]
    while words and words[-1].lower() in EDGE:
        del words[-1]
    return words


def _generic(word: str) -> bool:
    return (
        word.rstrip("s") in PRODUCT_NOUNS
        or word in PRODUCT_NOUNS
        or (search_glossary.is_category_word(word))
    )


def _names_something(words: Sequence[str]) -> bool:
    known = EDGE | VOCABULARY | leftovers.STOPWORDS | leftovers.USES | leftovers.PRIVATE
    plain = EDGE | VOCABULARY
    if len(words) > 1 and all(w[0].isupper() or w[0].isdigit() for w in words):
        return any(w.lower() not in plain for w in words)  # "Old Model": written as a name
    return any(
        len(w) > 1 and w not in known and w.rstrip("s") not in known and not _generic(w)
        for w in (word.lower() for word in words)
    )


def phrases(text: str) -> list[str]:
    """The product names a comparison request mentions, as typed (at most `MAX_PHRASES`)."""
    found: dict[str, str] = {}
    for part in SPLIT.split(NOISE.sub(" , ", text)):
        words = _words(part)
        if _names_something(words):
            label = " ".join(words)[:MAX_LABEL]
            found.setdefault(label.lower(), label)
    return list(found.values())[:MAX_PHRASES]


def _extra(word: str) -> bool:
    """A word a name need not contain: a product type ("laptop" for an ultrabook) or talk about
    the comparison ("battery")."""
    return _generic(word) or word in EDGE or word in VOCABULARY


def query(phrase: str) -> str:
    """The catalog search for a phrase. Every term must match, so extra words are left out."""
    words = phrase.split()
    return " ".join([w for w in words if not _extra(w.lower())] or words)


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", leftovers.SPACED_SIZE.sub(r"\1\2", text.lower()))


def _fits(token: str, name: set[str]) -> bool:
    return token in name or token.removesuffix("s") in name


def _name_forms(card: ProductCard) -> set[str]:
    """The words of the brand and name, also written together ("wifi", "type75")."""
    words = _tokens(f"{card.brand} {card.name}")
    return {"".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)}


def matches(phrase: str, cards: Sequence[ProductCard]) -> list[ProductCard]:
    """The products the phrase names: none, one, or several when it does not say which."""
    said = _tokens(phrase)
    fitting = [c for c in cards if all(_fits(t, _name_forms(c)) for t in said)]
    if not fitting and (rest := [t for t in said if not _extra(t)]):
        fitting = [c for c in cards if all(_fits(t, _name_forms(c)) for t in rest)]
    exact = [c for c in fitting if set(_tokens(c.name)) == set(said)]
    return exact if len(exact) == 1 else fitting
