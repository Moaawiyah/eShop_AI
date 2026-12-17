"""Heuristic patterns for personal data typed as free text (NFR-AI-003, SHOP-082).

Regular expressions and cue phrases: they catch the common, structured forms (conversational
names, street addresses, ID numbers, IBANs, account references, dates of birth) and keep
product language ("16 GB", "27 inch", "WH-1000XM5", prices) intact. They cannot catch
everything: a bare name with no cue phrase, a foreign address format or a number spelled out
in words passes. `has_residual_signals` is the broader, fail-closed check used by
`AI_PRIVACY_STRICT`. Every function here is pure; masks never contain the matched text.
"""

from __future__ import annotations

import re

NAME_MASK, ADDRESS_MASK, ID_MASK = "[name]", "[address]", "[id]"
ACCOUNT_MASK, DOB_MASK, REFERENCE_MASK = "[account]", "[dob]", "[reference]"

_APOS = "'\u2019"  # straight and typographic apostrophes
_CAP = rf"[A-Z][A-Za-z{_APOS}-]+"
# Words that follow a cue phrase but are not part of a name ("I am Looking for ...").
_NOT_NAME = (
    r"(?:Looking|Interested|Searching|Trying|Buying|Shopping|Wondering|Not|Also|Very|Just|Here|New|"
    r"Using|Currently|Based|After|Before|Building|Thinking|Planning|Hoping|Needing|Wanting|Still|"
    r"Really|Quite|So|Too|Sure|Happy|Sorry|Back|Open|Ready|Getting|Going|Having|Doing|Moving)"
)
_LOWER_STOP = (
    r"(?i:and|but|so|i|i'm|im|please|thanks|thank|because|for|looking|need|want|am|is|the|a|an|"
    r"my|at|from|to|with|in|on|or|if|as|it|we|you|can|could|would|how|what|which|who|that|this)"
)
_LOWER_WORD = rf"[A-Za-z][A-Za-z{_APOS}-]+"
_FIRST_NAME_WORDS = """
James John Robert Michael William David Richard Joseph Thomas Charles Christopher
Daniel Matthew Anthony Donald Steven Paul Andrew Joshua Kenneth Kevin Brian George
Timothy Ronald Edward Jason Jeffrey Ryan Jacob Gary Nicholas Eric Jonathan Stephen
Larry Justin Scott Brandon Benjamin Samuel Gregory Alexander Patrick Dennis Jerry Tyler
Aaron Henry Adam Douglas Nathan Peter Zachary Kyle Walter Harold Jeremy Ethan Carl
Keith Roger Gerald Christian Terry Sean Arthur Noah Lawrence Jesse Joe Bryan Billy
Bruce Albert Willie Gabriel Logan Alan Juan Wayne Roy Ralph Randy Eugene Vincent
Russell Elijah Louis Philip Bobby Johnny Oliver Harry Liam Mason Lucas Leo Sam Tom Ben
Dan Mary Patricia Jennifer Linda Elizabeth Barbara Susan Jessica Sarah Karen Lisa Nancy
Betty Margaret Sandra Ashley Kimberly Emily Donna Michelle Carol Amanda Dorothy Melissa
Deborah Stephanie Rebecca Sharon Laura Cynthia Kathleen Amy Angela Shirley Anna Brenda
Pamela Emma Nicole Helen Samantha Katherine Christine Debra Rachel Carolyn Janet
Catherine Maria Heather Diane Ruth Julie Olivia Joyce Kelly Lauren Christina Joan
Evelyn Judith Megan Andrea Cheryl Hannah Jacqueline Martha Gloria Teresa Sara Janice
Julia Marie Madison Abigail Sophia Isabella Amelia Ava Mia Chloe Ella Lily Zoe Ada
"""
FIRST_NAMES = tuple(re.findall(r"[A-Za-z]+", _FIRST_NAME_WORDS))
_FIRST = "(?:" + "|".join(FIRST_NAMES) + ")"
_TITLES = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof)\.?"
_RELATION = r"(?:wife|husband|son|daughter|mother|mum|mom|father|dad|friend|boss|brother|sister)"

# The cue stays in the text; only the name is masked (group "n").
NAME_PATTERNS = (
    re.compile(  # "my name is ada lovelace" (any case, up to three words, stops at filler)
        rf"(?i:\b(?:my name is|my name's|name is|known as|name:)\s+)"
        rf"(?P<n>(?!{_LOWER_STOP}\b){_LOWER_WORD}(?:\s+(?!{_LOWER_STOP}\b){_LOWER_WORD}){{0,2}})"
    ),
    re.compile(  # "I'm John Smith", "I am Ada" (capitalised, not "I am Looking")
        rf"(?i:\b(?:i am|i'm|im|call me)\s+)(?!{_NOT_NAME}\b)(?P<n>{_CAP}(?:\s+{_CAP}){{0,2}})"
    ),
    re.compile(rf"\b(?P<n>{_TITLES}\s+{_CAP}(?:\s+{_CAP})?)"),  # "Mr Smith"
    re.compile(  # "ship to John Smith", "deliver to Ada"
        rf"(?i:\b(?:ship(?:ped)? to|deliver(?:ed)? to|send to|addressed to|sent to|attn:?)\s+)"
        rf"(?!{_NOT_NAME}\b)(?P<n>{_CAP}(?:\s+{_CAP}){{0,2}})"
    ),
    re.compile(  # "for John Smith", "for my wife Mary": a known first name after for/to/from
        rf"\b(?i:for|to|from|with)\s+(?:(?i:my)\s+(?i:{_RELATION})\s+)?(?P<n>{_FIRST}(?:\s+{_CAP})?)\b"
    ),
)

_UNITS = (
    r"(?:gb|tb|mb|kb|hz|khz|mhz|ghz|mah|inch|inches|in|mm|cm|m|w|v|k|fps|ms|nm|pack|pcs|port|ports|"
    r"core|cores|way|bit|gen|usd|dollars|euro|euros|pounds|yen|year|years|day|days|month|months)"
)
_STREET = (
    r"(?:street|st|avenue|ave|road|rd|boulevard|blvd|lane|ln|crescent|terrace|highway|hwy|"
    r"parkway|pkwy|gardens)"
)
# Also product words ("1 TB Drive"), so the street name before them must be capitalised.
_SOFT = r"(?:Drive|Dr|Way|Place|Pl|Close|Court|Ct|Square|Sq)"
_NUMBER = r"\b\d{1,5}[A-Za-z]?(?:[-/]\d{1,5})?"
ADDRESS_PATTERNS = (
    re.compile(rf"(?i:{_NUMBER}\s+(?!{_UNITS}\b)(?:[a-z{_APOS}.-]+\s+){{1,3}}?{_STREET}\b\.?)"),
    re.compile(rf"{_NUMBER}\s+(?!(?i:{_UNITS})\b){_CAP}(?:\s+{_CAP}){{0,2}}\s+{_SOFT}\b\.?"),
    re.compile(
        r"(?i:\b(?:apt|apartment|suite|ste)\.?\s*#?\s*\d+[a-z]?\b|\bunit\s*#\s*\d+[a-z]?\b)"
    ),
    re.compile(r"(?i:\bp\.?\s?o\.?\s*box\s*\d+)"),
    re.compile(  # cue + code: "zip 94105", "postcode SW1A 1AA", "postal code K1A 0B1"
        r"(?i:\b(?:zip(?:\s*code)?|post(?:al)?\s*code)\b\s*[:#]?\s*(?:is\s+)?)"
        r"(?P<v>\d{5}(?:-\d{4})?|[A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2}|"
        r"[A-Za-z]\d[A-Za-z]\s*\d[A-Za-z]\d|\d{4,6})\b"
    ),
    re.compile(r",\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\b"),  # ", CA 94105"
    re.compile(r"\b[A-Z]\d[A-Z]\s?\d[A-Z]\d\b"),  # Canadian postcode
    re.compile(
        r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b(?<!GB)(?<!TB)(?<!MB)(?<!HZ)(?<!MM)(?<!CM)"
    ),  # UK postcode
)

_ID_CUE = (
    r"(?i:\b(?:ssn|social security(?: number)?|national insurance(?: number)?|nino|"
    r"national id(?: number)?|passport(?: number| no\.?)?|tax id|driver'?s? licen[cs]e(?: number)?)"
    r"\b\s*(?:is|:|#|no\.?|number)?\s*[:#]?\s*)"
)
ID_PATTERNS = (
    re.compile(r"(?<![\w-])\d{3}[- ]\d{2}[- ]\d{4}(?![\w-])"),  # SSN
    re.compile(r"\b[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b"),  # UK NI
    re.compile(_ID_CUE + r"(?P<v>(?=[A-Za-z0-9-]*\d)[A-Za-z0-9-]{5,16})\b"),
)
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,4})?\b")
BANK_PATTERNS = (
    re.compile(
        r"(?i:\b(?:account|acct|a/c|routing|sort\s*code|bsb)\b(?:\s+(?:number|no\.?|num|#))?"
        r"\s*(?:is|:|#)?\s*[:#]?\s*)(?P<v>\d[\d -]{5,22}\d)"
    ),
)

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATE = (
    rf"(?:\d{{1,4}}[/.\-]\d{{1,2}}[/.\-]\d{{1,4}}|(?:\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?)?{_MONTH}"
    rf"(?:\s+\d{{1,2}}(?:st|nd|rd|th)?)?(?:,?\s*(?:19|20)\d{{2}})?|(?:19|20)\d{{2}})"
)
DOB_PATTERNS = (
    re.compile(
        r"(?i:\b(?:born(?:\s+on|\s+in)?|dob|d\.o\.b\.?|date of birth|birth\s?date|birthday|b-day)\b"
        rf"\s*[:\-]?\s*(?:is\s+|was\s+|on\s+)?(?P<v>{_DATE})\b)"
    ),
    re.compile(r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]19\d{2}\b"),
)
REFERENCE_PATTERN = re.compile(
    r"(?i:\b(?:order|account|customer|member|membership|loyalty|reference|invoice|tracking|case|"
    r"ticket)\b(?:\s+(?:number|no\.?|num|id|ref))?\s*[:#]?\s*(?:is\s+)?)"
    r"(?P<v>[A-Za-z]{0,4}[-#]?(?:\d{5,}|\d{4}-\d{2,})[A-Za-z0-9-]*)"
)


def _iban_ok(match: re.Match[str]) -> bool:
    compact = re.sub(r"[ -]", "", match.group())
    return 15 <= len(compact) <= 34 and sum(c.isdigit() for c in compact) >= 6


def mask_iban(text: str) -> tuple[str, bool]:
    found = False

    def replace(match: re.Match[str]) -> str:
        nonlocal found
        if not _iban_ok(match):
            return match.group()
        found = True
        return ACCOUNT_MASK

    return _IBAN.sub(replace, text), found


def mask_names(text: str) -> tuple[str, bool]:
    """Mask the `n` group of every name pattern, keeping the cue phrase."""
    found = False

    def replace(match: re.Match[str]) -> str:
        nonlocal found
        found = True
        start, end = match.span("n")
        offset = match.start()
        whole = match.group()
        return whole[: start - offset] + NAME_MASK + whole[end - offset :]

    for pattern in NAME_PATTERNS:
        text = pattern.sub(replace, text)
    return text, found


def mask_all(text: str, patterns: tuple[re.Pattern[str], ...], mask: str) -> tuple[str, bool]:
    """Replace every match with `mask`; when a pattern has a group `v` only that value is masked
    and its cue phrase stays ("order [reference]"), so the refusal classifier still sees "order"."""
    found = False

    def replace(match: re.Match[str]) -> str:
        nonlocal found
        found = True
        if match.groupdict().get("v") is None:
            return mask
        start, end = match.span("v")
        whole = match.group()
        return whole[: start - match.start()] + mask + whole[end - match.start() :]

    for pattern in patterns:
        text = pattern.sub(replace, text)
    return text, found


# --- Residual signals (AI_PRIVACY_STRICT): broader and deliberately over-inclusive. ---
_CUES = re.compile(
    r"(?<!\[)(?i:\b(?:my name is|my name's|i live (?:at|on|in)|my address|lives at|my number|"
    r"my phone|ssn|social security|passport|iban|account number|date of birth|dob|born on)\b)"
    r"(?!\s*(?:is|:|#)?\s*(?:\[|$))"
)
_HANDLE = re.compile(r"(?<!\w)@\w{2,}")
_DIGITS = re.compile(r"(?<![\w$£€])\d(?:[\d,. -]*\d)?")
_MONEY_AFTER = re.compile(
    r"\s*(?i:dollars?|usd|yen|euros?|eur|gbp|pounds?|mah|mm|cm|hz|gb|tb|mb|w|nits|ppi|g)\b"
)
_CAPS = re.compile(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})+\b")
_COMMON_WORDS = """
show compare recommend find suggest which what how can could please is are do does the
and for with under over best good cheap laptop laptops phone phones monitor monitors
apple samsung sony dell lenovo asus acer microsoft google logitech bose canon nikon
intel amd nvidia macbook iphone ipad galaxy pixel surface windows android pro max ultra
plus air mini lite xps thinkpad zenbook spectre envy yoga razer corsair kingston
sandisk seagate western digital anker belkin jabra sennheiser garmin fitbit gopro
oneplus xiaomi huawei nokia motorola hp lg tcl hisense philips panasonic toshiba tablet
tablets headphones earbuds speaker speakers keyboard mouse camera cameras tell give
need want looking recommendation adobe photoshop premiere final cut office excel word
zoom teams chrome safari firefox linux ubuntu
"""
_COMMON_CAPS = frozenset(re.findall(r"[a-z]+", _COMMON_WORDS))


def has_residual_signals(text: str) -> bool:
    """True when `text` (already redacted) still looks like it carries personal data: a cue
    phrase whose value was not masked, a handle, a long bare number that is not an amount or
    a quantity, or two capitalised words that are not product or shopping vocabulary."""
    if _CUES.search(text) or _HANDLE.search(text):
        return True
    for match in _DIGITS.finditer(text):
        if sum(c.isdigit() for c in match.group()) >= 6 and not _MONEY_AFTER.match(
            text, match.end()
        ):
            return True
    for match in _CAPS.finditer(text):
        if any(word.lower() in _COMMON_CAPS for word in match.group().split()):
            continue
        following = text[match.end() :].split(maxsplit=1)
        if following and (following[0][0].isdigit() or following[0].lower() in _COMMON_CAPS):
            continue  # "Vexel Strider 15", "Zorbex Phantom laptop": a product name, not a person
        return True
    return False
