"""Secrets typed as free text (NFR-AI-003, NFR-PRIV-002): passwords, passcodes, PINs, card
security codes, API keys and tokens.

A value is masked when it follows a cue and looks like a secret, or has the shape of a known
key. Shopping text stays as typed: "password manager", "8 pin connector", "a PIN pad",
"security key", model codes and prices. Heuristic: a secret made of ordinary words with no cue
passes; a refused message is withheld from the conversation whatever this finds.

Every quantifier is bounded or anchored by a cue, so matching stays linear.
"""

from __future__ import annotations

import re

SECRET_MASK = "[secret]"  # noqa: S105  # a mask, not a secret

_PASSWORD = r"pass ?word|passwd|passcode|pass ?phrase|pwd"  # noqa: S105  # cue words
_STRONG = (  # cues whose value may follow without a link word
    rf"{_PASSWORD}|api[ _-]?key|(?:access|auth|bearer|refresh)[ _-]?token|cvv2?|cvc2?|otp"
    r"|secret[ _-]?access[ _-]?key|(?:client|secret|private|access)[ _-]?(?:secret|key)"
    r"|pin[ _-]?(?:code|number)|(?:recovery|backup|verification|security|one[- ]time)[ _-]?code"
)
_WEAK = r"token|secret|pin"  # also product words
_APOS = r"['\u2019]"
_START = r"(?<![A-Za-z])"  # not `\b`: "DB_PASSWORD" holds a cue
# the link between a cue and its value: "is", "'s", ":", "=", "->" and their combinations
_PUNCT = r"(?: ?(?:[:=]|->|=>)| -)"
_COPULA = (
    rf"(?:{_APOS}s| is| was|,? it(?:{_APOS}s| is)|(?: has been)? (?:set|changed|reset) to)"
    r"(?: (?:still|now|currently|just|(?:set|changed|reset) to))?"
)
_LINK = rf"(?:{_COPULA}(?:{_PUNCT} ?| )|{_PUNCT} ?)"
_ABOUT = r"(?: (?:for|to|of|on)(?: [\w'.-]{1,20}){1,3}?)?"
_OWNER = r"(?:my|our)(?: [a-z-]{1,15}){0,2}? "
_QUOTE = r"[\"']?"
_BODY = r"[^\s,;\"']{3,128}"
_END = r"(?=[\"']?(?:$|[,;]|\.(?:$| )| (?:and|please|but|thanks) ))"
_SPEC = (  # quantities, ranges, versions and prices are not secrets
    r"(?!(?:\d+(?:\.\d+)?-?(?:w|watts?|v|gb|tb|mb|hz|khz|mhz|ghz|k|p|mm|cm|in|inch(?:es)?|pins?"
    r"|bit|digits?|mah|nits|fps|months?|years?|days?)|\d{1,2}[-+x]\d{1,2}|\d\.\d+|m\.2|2fa|\$\d[\d.,]*)"
    r"(?![\w-]))"
)
# a digit, or a symbol inside the value: what ordinary words after a cue do not have
_DIGITY = r"(?=[^\s,;]{0,64}?(?:\d|[!@#$%^&*+=_~][^\s,;]))"
_MIXED = r"(?=[^\s,;]{0,64}?\d)(?=[^\s,;]{0,64}?[A-Za-z])"  # a digit and a letter
_NOT = (  # "my password is wrong"
    r"(?!(?:not|too|the|a|an|wrong|incorrect|invalid|expired|missing|gone|lost|forgotten|weak"
    r"|strong|safe|secure|broken|working|required|protected|supported|correct|reset|changed"
    r"|compromised)\b)"
)
_MODEL = r"(?!(?-i:[A-Z]{1,4}-\d{2,5})(?![\w-]))"  # "security code SC-200"
_SOCKETS = r"(?!(?:1150|1151|1155|1156|1200|1366|1700|1718|1851|2011|2066)(?!\d))"


def _value(looks: str = "") -> str:
    return rf"{_QUOTE}{_SPEC}{looks}(?P<v>{_BODY})"


def _cue(cues: str, between: str, value: str) -> re.Pattern[str]:
    return re.compile(rf"(?i){_START}(?:{cues})(?![A-Za-z]){between}{value}")


PATTERNS = (
    _cue(_STRONG, rf"{_ABOUT}{_LINK}", _value(_DIGITY)),
    _cue(_STRONG, " ", _MODEL + _value(_DIGITY)),
    _cue(rf"{_WEAK}|pw", rf"{_ABOUT}{_LINK}", _value(_DIGITY)),
    _cue("pass", _LINK, _value(_MIXED)),
    _cue("pw|pass", " ", _value(_MIXED)),
    _cue("token", " ", _value(_MIXED + r"(?=[^\s,;]{8})")),
    re.compile(  # "pin 4821", but not "8 pin 3090" or a socket's pin count
        rf"(?i)(?<!\d[ -]){_START}pin (?![\d.]*[-+]){_SOCKETS}(?P<v>\d{{4,8}})(?![\w.-])"
    ),
    # letters only: the shopper's own, "my password is correcthorse", or written as a setting
    _cue(
        rf"{_OWNER}(?:{_PASSWORD}|pw|pass|api[ _-]?key)",
        rf"{_ABOUT}{_LINK}",
        rf"{_QUOTE}{_NOT}{_SPEC}(?P<v>{_BODY}){_END}",
    ),
    _cue(
        rf"{_PASSWORD}|pw|api[ _-]?key",
        rf"(?:{_COPULA})?(?: ?(?:[:=]|->|=>)) ?",
        rf"{_QUOTE}{_NOT}{_SPEC}(?P<v>{_BODY}){_END}",
    ),
    _cue(rf"{_PASSWORD}|api[ _-]?key|token|secret", r" ?= ?", rf"{_QUOTE}{_NOT}{_value()}"),
    _cue("pass ?phrase", rf"{_ABOUT}{_LINK}", rf"{_QUOTE}{_NOT}(?P<v>[^,;.!?\n\"]{{3,128}})"),
    re.compile(  # DB_PASSWORD: x, AWS_SECRET_ACCESS_KEY=x, dbPassword=x
        r"(?i)(?<!\w)(?=\w{0,40}?(?:password|passwd|passcode|pwd|secret|token|api_?key))"
        r"(?=[A-Za-z0-9]{0,40}_|\w{0,70}=|(?-i:[a-z]{1,30}[A-Z]))"  # a variable's name
        rf"\w{{3,70}} ?[:=] ?{_QUOTE}(?P<v>{_BODY})"
    ),
    # "Kettle-4417 is my password", "I use correcthorse as my password"
    re.compile(
        rf"(?i)(?<!\S)(?=[^\s]{{0,64}}?[\d!@#$%^&*])(?P<v>[^\s,;\"']{{4,128}}) is (?:my|our) "
        rf"(?:new )?(?:{_STRONG}|pin)\b"
    ),
    re.compile(
        rf"(?i)\b(?:use|using|used|chose|set) {_QUOTE}(?!(?:this|that|them)\b){_SPEC}"
        rf"(?P<v>{_BODY}){_QUOTE} as (?:my|our|the|a) (?:new )?(?:{_STRONG}|pin)\b"
        r"(?! ?(?:manager|keeper|vault|generator|app))"
    ),
    re.compile(
        r"(?i)\bauthorization\b[\"']? ?[:=] ?[\"']?(?:basic|bearer|token|apikey) "
        r"(?P<v>[^\s,;\"']{6,512})"
    ),
    # known key shapes, with or without a cue
    re.compile(r"(?i)\b(?:sk|rk|pk)[-_](?:[a-z0-9]{1,12}[-_]){0,3}[a-z0-9]{16,}"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[abprs]-)[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[A-Za-z0-9_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    re.compile(r"(?i:\bbearer )(?P<v>(?=[A-Za-z0-9._~+/-]{0,64}?\d)[A-Za-z0-9._~+/=-]{16,})"),
    re.compile(r"://[^/\s:@]{1,64}:(?P<v>[^/\s@]{1,128})@"),
    re.compile(r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----[\s\S]*"),
)
