"""The words of a comparison request: the parts that can hold a product name, and which words
can never be one. `compare_match` finds the catalog's names among them."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.ai import leftovers
from app.modules.ai.fallback import PRODUCT_NOUNS
from app.modules.catalog import search_glossary

_DELIMITER = (  # words that are in no product name, so a name ends before them
    r"vs\.?|versus|and|with|against|or|to|for|in|on|which|that|but|because|if|when|than|by|of"
    r"|regarding|so|i|i'm|me|is|are|should|can|could|would|will|help|please|thanks|cheers|hi|hello"
    r"|compare|comparing|comparison|between|before|after"
)
_AMOUNT = (
    r"(?:under|below|over|above|around|less than|more than|up to|budget (?:is|of)) {0,3}"
    r"\$?\d[\d,.]{0,12}|\$\d[\d,.]{0,12}|\d[\d,.]{0,12} ?(?:dollars|usd|bucks)"
)
SPLIT = re.compile(
    rf"(?i)(?<![\w-])(?:{_AMOUNT}|{_DELIMITER})(?![\w'-])|[,/&;:?!()\"|+]|\.(?=\s|$)"
)
# after these a lone capitalised word stands where a product is named ("X and Zorblatt")
_SLOT = re.compile(
    r"(?i)(?:(?<![\w-])(?:vs\.?|versus|and|with|against|or|to|than|between|compare)"
    r"|[,/&|+])$"
)
NOISE = re.compile(r"\[[a-z ]{1,12}\]|(?i:https?://|www\.)\S{0,200}")
WORD = re.compile(r"[A-Za-z0-9][\w.'-]*")
EDGE = frozenset(
    "the a an please pls thanks thank cheers my your our me of is are how does do can could you "  # noqa: SIM905
    "i i'm we want would like see comparing comparison difference differences between what "
    "what's whats better best and also too just tell show give".split()
)
TALK = frozenset(  # about the comparison itself, never part of what tells two products apart
    "it them they these those one ones two three four five six first second third fourth fifth "  # noqa: SIM905
    "sixth top last shown showed above previous results suggested recommended mentioned listed "
    "ram memory storage screen display battery life camera price prices weight performance speed "
    "size resolution refresh rate specs spec specifications features sound quality noise "
    "cancelling ports color colour design value terms faster lighter bigger smaller newer longer "
    "louder sharper mate similar else has have each side head differ main unsure choose decide "
    "pick explain detail details worth opinion advise student there hey yo thx ty lol cool great "
    "perfect alright okay ok now next quick question hmm actually wanna let asap today tonight "
    "instead quickly real".split()
)
SPACED_SIZE = re.compile(r"(?i)(?<![\w.])(\d[\d.]{0,8}) ?(gb|tb)\b")


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    low: str
    capital: bool  # written as a name (not only because a sentence starts there)

    @property
    def digit(self) -> bool:
        return any(c.isdigit() for c in self.low)

    @property
    def ordinary(self) -> bool:
        plain = self.low.removesuffix("s")
        known = EDGE | TALK | leftovers.STOPWORDS | leftovers.USES | leftovers.PRIVATE
        return "'" in self.low or self.low in known or plain in known

    @property
    def generic(self) -> bool:
        singular = self.low.rstrip("s")
        return (
            singular in PRODUCT_NOUNS
            or self.low in PRODUCT_NOUNS
            or search_glossary.is_category_word(self.low)
        )


@dataclass(frozen=True, slots=True)
class Part:
    words: tuple[Word, ...]
    slot: bool  # stands where a product to compare is named
    comma: bool  # and only punctuation says so


def _words(text: str, initial: bool) -> tuple[Word, ...]:
    found = [w.rstrip(".-'").removesuffix("'s") for w in WORD.findall(text)]
    return tuple(
        Word(w, w.lower(), w[:1].isupper() and not (initial and i == 0))
        for i, w in enumerate(found)
        if w
    )


def parts(message: str) -> list[Part]:
    """The stretches of the message between delimiters, in order."""
    text = NOISE.sub(" , ", message.replace("\u2019", "'"))
    text = SPACED_SIZE.sub(r"\1\2", text)  # "500 GB" is one word
    found: list[Part] = []
    start, before = 0, ""
    for match in [*SPLIT.finditer(text), None]:
        end = match.start() if match else len(text)
        lead = text[:start].rstrip()
        words = _words(text[start:end], not lead or lead[-1] in ".!?")
        if words:
            slot = not before or _SLOT.search(before) is not None
            found.append(Part(words, slot, before == ","))
        if match:
            start, before = match.end(), match.group()
    return found
