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

_STRONG = (  # cues whose value may follow without "is" or ":"
    r"pass ?word|passwd|passcode|pass ?phrase|pwd|api[ _-]?key|(?:access|auth|bearer|refresh)"
    r"[ _-]?token|client[ _-]?secret|secret[ _-]?key|private[ _-]?key|cvv2?|cvc2?"
    r"|(?:recovery|backup|verification|security|one[- ]time)[ _-]?code|otp"
)
_WEAK = r"pw|token|secret|pin(?:[ _-]?(?:code|number))?"  # also product words
_OWNER = r"(?:my|our)(?: [a-z-]{1,15}){0,2}? "
_ABOUT = r"(?: (?:for|to|of|on)(?: [\w'.-]{1,20}){1,3}?)?"
_LINK = r"(?: ?[:=] ?| is (?:still |now )?| was | - )"
_QUOTE = r"[\"']?"
_END = r"(?=[\"']?(?:$|[,;]|\.(?:$| )| (?:and|please|but) ))"
# a digit, or a symbol inside the value: what ordinary words after a cue do not have
_LOOKS = r"(?=[^\s,;]{0,64}?(?:\d|[!@#$%^&*+=_~][^\s,;]))"
_VALUE = r"(?P<v>[^\s,;\"']{3,128})"
_NOT = (  # "my password is wrong"
    r"(?!(?:not|too|the|a|an|wrong|incorrect|invalid|expired|missing|gone|lost|forgotten|weak"
    r"|strong|safe|secure|broken|working|required|protected|correct|reset|changed|compromised)\b)"
)

PATTERNS = (
    re.compile(rf"(?i)\b(?:{_STRONG}){_ABOUT}(?:{_LINK}| ){_QUOTE}{_LOOKS}{_VALUE}"),
    re.compile(rf"(?i)\b(?:{_WEAK}){_ABOUT}{_LINK}{_QUOTE}(?=[^\s,;]{{0,64}}?\d){_VALUE}"),
    # letters only: the shopper's own, "my password is correcthorse"
    re.compile(
        rf"(?i)\b{_OWNER}(?:{_STRONG}|{_WEAK}){_ABOUT}(?: ?[:=] ?| is | - )"
        rf"{_QUOTE}{_NOT}{_VALUE}{_END}"
    ),
    re.compile(rf"(?i)\b(?:pass ?word|passcode|pwd)(?: ?[:=] ?){_QUOTE}{_NOT}{_VALUE}{_END}"),
    # "Kettle-4417 is my password"
    re.compile(
        rf"(?i)(?<!\S)(?=[^\s]{{0,64}}?[\d!@#$%^&*])(?P<v>[^\s,;\"']{{4,128}}) is (?:my|our) "
        rf"(?:new )?(?:{_STRONG}|pin)\b"
    ),
    # known key shapes, with or without a cue
    re.compile(r"\b(?:sk|rk|pk)[-_](?:live_|test_|proj-|ant-|demo-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[abprs]-)[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[A-Za-z0-9_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"),
    re.compile(r"(?i:\bbearer )(?P<v>(?=[A-Za-z0-9._~+/-]{0,64}?\d)[A-Za-z0-9._~+/=-]{16,})"),
    re.compile(r"://[^/\s:@]{1,64}:(?P<v>[^/\s@]{1,128})@"),
    re.compile(r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----[\s\S]*"),
)
