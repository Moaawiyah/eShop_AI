"""Which product a message asks for, and whether it continues the previous request.

A follow-up keeps the earlier category and specifications. Words that describe a
part ("at least 16 GB RAM", "a 4K display", "with more storage") never change the category.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping

from app.modules.ai import resolve
from app.modules.ai.wording import mask

_PART = r"(?:ram|memory|storage|display|screen|panel|battery|graphics|processor|camera|resolution)"
_UNIT = r"(?:gb|tb|hz|mp|mah|inch(?:es)?|watts?|kg|lbs?|hours?)"
_KIT = r"(?! ?(?:kit|module|stick)s?\b)"
_STORE = r"(?:ram|memory|storage|ssd|hdd|nvme|disk|drive)"
SPEC_PHRASES = (
    re.compile(rf"\b\d[\d.,]* ?-?{_UNIT}\b(?:(?: of)? {_STORE}\b{_KIT})?"),
    # a part being specified: "RAM: 16", "storage of 1", "the screen needs to be ..."
    re.compile(
        rf"\b(?:{_PART}|ssd)(?: size| capacity)?(?: ?[:=]| of| at least| min(?:imum)?(?: of)?"
        r"| (?:should|must|needs? to|has to|to) be| is)+(?= )"
    ),
    re.compile(rf"\b(?:more|better|bigger|larger|extra|faster|longer|higher) {_PART}\b{_KIT}"),
    re.compile(
        r"\b(?:4k|8k|uhd|qhd|full hd|1080p|1440p|oled|ips)(?=(?: |-)(?:display|screen|panel|"
        r"resolution|one|ones)\b)(?:[ -](?:display|screen|panel|resolution))?"
    ),
)
# only said of a product that is already being discussed
OF_PREVIOUS = re.compile(
    rf"\b(?:with|has|have|having|and) (?:(?:a|an|the) )?(?:[\w-]+ )?{_PART}\b{_KIT}"
    r"|\b(?:with|has|have|having|and) (?:(?:a|an) )?(?:\d\S* )?(?:ssd|hdd|nvme|disk|drive)\b"
)
# "show me a 1TB SSD" asks for the part itself, unlike "1TB SSD" said about a laptop
SHOP_FOR_PART = re.compile(
    rf"\b(?:show|find|get|recommend|buy|sell)(?: me)?(?: (?:a|an|some))?(?: \d\S*(?: {_UNIT})?)?"
    r" (?:ssd|hdd|disk|drive)\b"
)
# "I also need a 1TB SSD", "I need a 1TB SSD too": a second item, not a specification
_ONE_PART = (
    r"(?:a|an|another) (?:\d\S* (?:(?:gb|tb) )?)?(?:[a-z]+ )?(?:ssd|hdd|disk|drive)"
    r"\b(?! (?:in|inside)\b)"
)
_WANT = r"(?:need|want|get|buy|add|like)"
SECOND_ITEM = re.compile(
    rf"\b(?:also|additionally) (?:[\w']+ ){{0,3}}{_WANT} {_ONE_PART}"
    rf"|\b{_WANT} {_ONE_PART}[^.,;|]{{0,20}}?\b(?:too|as well|also)\b"
    r"|\b(?:a )?(?:separate|second|another) (?:\d\S* (?:(?:gb|tb) )?)?(?:external )?"
    r"(?:ssd|hdd|disk|drive)\b(?! (?:in|inside|slot|bay)\b)"
)
# "more RAM for my laptop": a part for something the shopper owns
FOR_OWNED = re.compile(
    rf"\b(?:{_PART}|ssd|hdd|nvme|disk|drive)\b.{{0,40}}?\bfor (?:my|our|his|her|their) "
    r"(?:[\w-]+ )?(?:laptop|notebook|pc|computer|desktop|phone|smartphone|tablet|console|macbook)\b"
    # the device ends the phrase: "my computer science course" and "my phone calls" are uses
    r"(?=$| ?[.,;!?|]| (?:under|below|please|too|as|also|and|but|with|without|that|which|is|up"
    r"|max|budget|or|at|now|instead|from|i|for|because|so)\b)"
)
DRIVE = re.compile(r"\b(?:drive|disk|hdd)\b")
# "for my phone calls", "for my computer science course": the device names a use
DEVICE_USE = re.compile(
    r"\bfor (?:my|our|his|her|their) (?:[\w-]+ )?"
    r"(?:laptop|pc|computer|desktop|phone|tablet|console)"
    r" (?:science|calls?|course|class|studies|work|job|games?|lessons?|business)\b"
)
SWITCH = re.compile(
    r"\b(?:instead|meant|actually|rather|what about|how about|same|make (?:that|it)|switch|also"
    r"|another|cheaper)\b"
)


def asks_for_a_part(text: str) -> bool:
    """A component as an item of its own, whatever was being discussed."""
    return any(p.search(text) for p in (FOR_OWNED, SHOP_FOR_PART, SECOND_ITEM))


def named_category(
    text: str, categories: Collection[tuple[str, str]], *, has_previous: bool
) -> str | None:
    """The product type the message names (`text`: prepared, budget and brands masked)."""
    if asks_for_a_part(text):
        part = resolve.head_category(text, categories)
        if part is None and DRIVE.search(text) and any(s == "storage" for s, _ in categories):
            return "storage"  # "another 2TB drive": no category is named "drive"
        return part
    patterns = (*SPEC_PHRASES, OF_PREVIOUS, DEVICE_USE) if has_previous else SPEC_PHRASES
    masked = mask(text, [m.span() for p in patterns for m in p.finditer(text)])
    found = resolve.head_category(masked, categories)
    if found is None and not has_previous:  # "I need 32 GB of RAM": the part is the product
        found = resolve.head_category(text, categories)
    return found


def continues(
    text: str, named: str | None, previous: str | None, parents: Mapping[str, str | None]
) -> bool:
    """False only for a message that asks for an unrelated product without saying it changes
    its mind ("headphones please" after laptops): the category and specifications then end."""
    if named is None or previous is None:
        return True
    related = named in resolve.lineage(previous, parents) or previous in resolve.lineage(
        named, parents
    )
    if not related and asks_for_a_part(text):
        return False  # "I also need ..." adds an item; it does not change the earlier one
    return related or SWITCH.search(text) is not None


def category_words(
    category: str,
    categories: Collection[tuple[str, str]],
    parents: Mapping[str, str | None],
    aliases: Mapping[str, str],
) -> list[str]:
    """Phrases that name `category`, its ancestors or its subcategories."""
    family = {
        slug
        for slug, _ in categories
        if slug in resolve.lineage(category, parents) or category in resolve.lineage(slug, parents)
    }
    phrases = [phrase for phrase, slug in aliases.items() if slug in family]
    for slug, name in categories:
        if slug in family:
            phrases += [*slug.split("-"), *resolve.tokens(name)]
    return phrases
