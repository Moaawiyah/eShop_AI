"""What is left of a message after everything understood was blanked: words the assistant did
not turn into a filter. They are reported, so no requirement is dropped silently.

Only short, plain words are echoed (bounded in number and length); the text has already been
redacted.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.modules.ai.wording import MASK

STOPWORDS = frozenset(
    """
a an the i i'm im i'd i'll i've me my we our us you your he she his her they them their it its
it's that's this these those there here is are was be been being am do does did don't doesn't
have has had having can can't could would should will won't wouldn't shall may might must
want wants wanted need needs needed looking look find show give get gets got go going see
recommend suggest buy purchase like likes love prefer please thanks thank hi hello hey some any
all one ones option options something anything thing things kind type sort model models product
products item items device devices which what who how when where why with without and or but not
no nor of for to from in on at by as than then so if also too only just really very quite pretty
good great nice best better top new decent solid reliable quality cheap cheaper cheapest
affordable inexpensive expensive budget price priced prices cost costs spend afford under over
below above less more most least max maximum min minimum around about up down limit range between
dollars dollar usd bucks grand money store shop sell sells sold have stock available availability
catalog catalogue out left now today actually instead rather meant sorry same make keep change
switch ok okay sure yes use uses using work works support supports supported run runs running
come comes built made brand brands branded called offer offers carry carries list instead well
lot bit much many other others another else again anyway maybe perhaps think thinking happy
able help let ask question know tell options suitable fine right way time year years new
daughter son wife husband partner friend mom mum dad kid kids child children gift present
myself yourself himself herself someone somebody person please kindly greatly
rating rated reviews review popular recommended that ideally preferably raise lower increase
decrease computer computers laptop laptops kit kits hundred thousand after since care fan
nothing problem mind first second bought old extra beats fancy name add either worries
leave into done besides doubt broke separate rush heavy huge tag wait never owned
charge anymore included include exclude excluded pass off table nope nah yup
skip last saying
grandmother grandfather grandma grandpa parents brother sister
""".split()  # noqa: SIM905
)
# never echoed: markup, addresses and links, what follows an introduction of a person
MARKUP = re.compile(
    r"<[^<>]{0,200}>|\[[a-z_ ]{1,30}\]|(?<!\S)[a-z]{1,20}=\S{0,200}"  # and redaction marks
    r"|(?<!\S)\S{0,200}(?://|www\.|@|\.(?:com|net|org|io)\b)\S{0,200}"
    r"|\b(?:password|passcode|pin|cvv|cvc|code|account|order)(?: (?:is|number|no))?"
    r"[ :#=]{1,3}\S{1,40}"
    r"|\b(?:name is|named|called) [a-z']{2,20}(?: [a-z']{2,20})?"
    r"|\b(?:son|daughter|wife|husband|partner|friend|mom|dad|brother|sister|boss) [a-z']{2,20}"
)
PRIVATE = frozenset(  # health words are not product requirements and are not repeated
    "adhd allergy anxiety arthritis asthma autism autistic blind cancer deaf dementia depression "  # noqa: SIM905
    "diabetes diabetic disability disabled dyslexia epilepsy injury insomnia migraine migraines "
    "pregnant pregnancy surgery therapy tinnitus".split()
)
_UNITS = (
    r"(?:gb|tb|mb|hz|khz|mhz|ghz|mp|mah|wh|ms|dpi|nits|fps|w|watts?|kg|lbs?|inch(?:es)?|in"
    r"|cm|mm|k|p)"
)
SPACED_SIZE = re.compile(rf"(?<![a-z0-9.])(\d[\d.,]*)[ -]({_UNITS})(?![a-z0-9])")
MEASURE = re.compile(rf"\d+(?:\.\d+)?{_UNITS}|\d{{3,6}}")
SIZE = re.compile(rf"(?<![a-z0-9.-])\d+(?:\.\d+)?{_UNITS}(?![a-z0-9-])")
# what the product is for is not a specification the catalog has: neither filtered nor reported
USES = frozenset(
    "video videos editing edit photo photos photography gaming games travel travelling traveling "  # noqa: SIM905
    "study studying school college university student students work working office home running "
    "gym sport sports music movie movies streaming programming coding design browsing everyday "
    "daily commuting".split()
)
WORD = re.compile(r"[a-z0-9][a-z0-9+']*(?:[.-][a-z0-9+]+)*")
BREAK = re.compile(r"[,;.!?()|]| (?:and|or|but|with|without|for) ")
MAX_PHRASES = 6
MAX_WORDS = 3
MAX_WORD = 20


def unapplied_phrases(text: str, consumed: Iterable[str] = ()) -> list[str]:
    """`text` is prepared and masked; `consumed` are further words that are understood."""
    known = STOPWORDS | USES | PRIVATE | set(consumed)
    phrases: list[str] = []
    text = MARKUP.sub(" | ", text).replace(MASK, " | ")
    text = SPACED_SIZE.sub(r"\1\2", text)  # "16 gb" is one thing
    for part in BREAK.split(f" {text} "):
        run: list[str] = []
        for word in [*WORD.findall(part), ""]:
            plain = word.strip("'").removesuffix("'s")
            keep = MEASURE.fullmatch(plain) is not None or (
                2 < len(plain) <= MAX_WORD
                and plain not in known
                and plain.rstrip("s") not in known
                and not plain.replace(".", "").isdigit()
            )
            if keep:
                run.append(plain)
                continue
            if run:
                phrases.append(" ".join(run[-MAX_WORDS:]))
                run = []
    return list(dict.fromkeys(phrases))[:MAX_PHRASES]


def measurements(text: str) -> list[str]:
    """Only the sizes left over, for a message whose other words are the search query."""
    spaced = SPACED_SIZE.sub(r"\1\2", text.replace(MASK, " | "))
    return list(dict.fromkeys(SIZE.findall(spaced)))[:MAX_PHRASES]
