"""The words around an amount that say which limit it is (negation is read in `negation`)."""

from __future__ import annotations

import re

_ARTICLE = r"(?: ?[:=]| (?:is|of|about|around|roughly|like|only|just|a|an|the|my|to))*"
# comparatives directly before an amount; "up" bounds from below unless negated, "down" from above
COMPARATIVE = re.compile(
    r"(?:\b(?:(?P<up>more than|over|above|higher than|greater than|pricier than|dearer than"
    r"|costlier than|more pricey than|more expensive than|more costly than|exceed(?:s|ed|ing)?"
    r"|beyond|past|in excess of)"
    r"|(?P<down>less than|under|below|cheaper than|lower than|less expensive than"
    r"|less costly than))"
    r"|(?P<symbol>(?P<gt>(?<![-=<])>=?|\u2265)|<=|=<|<|\u2264))"
    rf"{_ARTICLE} ?$"
)
MAX_BEFORE = re.compile(
    r"\b(?:up to|upto|max|maximum|within|budget|limit|ceiling|cap|at most|around|about|roughly"
    rf"|spend|afford|stretch to|go up to|go to|top out at|pay){_ARTICLE} ?$"
)
MIN_BEFORE = re.compile(rf"\b(?:at least|from|starting at|starting from|min|minimum){_ARTICLE} ?$")
MAX_AFTER = re.compile(
    r" ?,? ?(?:(?:or (?:less|under|below|cheaper|lower))|max(?:imum)?|tops|at (?:the )?most"
    r"|budget|limit|to spend|to work with"
    r"|is (?:my|the) (?:absolute )?(?:budget|limit|max(?:imum)?|ceiling|cap|most))\b"
)
MIN_AFTER = re.compile(r" ?(?:(?:or|and) (?:more|up|above|over|higher)\b|\+|minimum\b|at least\b)")
# "over $900 is too much", "more than $900 won't work": rejected afterwards
REJECTED_AFTER = re.compile(
    r" ?(?:(?:is|are|would be|will be|'s) (?:(?:way|far|just|simply|a bit) )?"
    r"(?:too (?:much|expensive|pricey|costly|high|steep|dear|cheap|heavy|big|small)"
    r"|out(?: of (?:the question|my (?:budget|range)))?"
    r"|(?:not (?:ok|okay|an option|possible|acceptable|affordable|for me)))"
    r"|(?:isn't|won't|wouldn't|doesn't|does not|will not|is not) (?:an option|ok|okay|work"
    r"|going to work|do))\b"
)
# "I have 900 for a laptop": money only when nothing is counted
MEANS_BEFORE = re.compile(
    r"\b(?:(?P<have>i have|i've got|i have got|i got)|(?P<with>with)|for)"
    r" (?:(?:about|around|only|just) )?$"
)
MEANS_AFTER = re.compile(r" (?:for|to|on|in total|as my)\b")
# A bare number is read as money only when nothing follows it that it could be counting.
CLAUSE_END = re.compile(r" ?(?:$|[.,;!?|]|(?:but|and|please|only|total|or so)\b)")
# a number right after one of these counts that property: "dpi over 10000", "refresh of at least"
SPEC_BEFORE = re.compile(
    r"\b(?:ram|memory|storage|ssd|capacity|battery|mah|screen|display|refresh(?: rate)?|dpi"
    r"|sensitivity|speed|brightness|resolution|rpm)(?: of| is| ?:)?"
    r"(?: (?:not|no))?(?: (?:at least|over|above|more than|min(?:imum)?(?: of)?|from))? ?$"
)
