"""The words around an amount that say which limit it is (negation is read in `negation`)."""

from __future__ import annotations

import re

_ARTICLE = r"(?: ?[:=]| (?:is|of|about|around|roughly|like|only|just|a|an|the|my|to))*"
# comparatives directly before an amount; "up" bounds from below unless negated, "down" from above
COMPARATIVE = re.compile(
    r"(?:\b(?:(?P<up>more than|more then|over|above|higher than|greater than|pricier than"
    r"|dearer than|costlier than|more pricey than|more expensive than|more costly than"
    r"|exceed(?:s|ed|ing)?|beyond|past|in excess of|upwards of|north of)"
    r"|(?P<down>less than|less then|under|below|cheaper than|cheeper than|lower than"
    r"|less expensive than|less costly than|sub[ -]?))"
    r"|(?P<symbol>(?P<gt>(?<![-=<])>=?|\u2265)|<=|=<|<|\u2264))"
    rf"{_ARTICLE} ?$"
)
MAX_BEFORE = re.compile(
    r"\b(?:up to|upto|max|maximum|within|budget|limit|ceiling|cap|at most|around|about|roughly"
    r"|spend|afford|keep it (?:to|at)|stretch to|go up to|go to|top out at|max out at|pay)"
    rf"{_ARTICLE} ?$"
)
MIN_BEFORE = re.compile(
    rf"\b(?:at least|from|starting (?:at|from|around)|min|minimum){_ARTICLE} ?$"
)
MAX_AFTER = re.compile(
    r" ?,? ?(?:(?:or (?:less|under|below|cheaper|lower))|max(?:imum)?|tops|at (?:the )?most"
    r"|(?:budget|limit)(?!\s*(?:is|of|:)?\s*\$?\s*\d)|to spend|to work with"
    r"|is (?:my|the) (?:absolute )?(?:budget|limit|max(?:imum)?|ceiling|cap|most))\b"
)
MIN_AFTER = re.compile(
    r" ?(?:(?:(?:or|and) (?:more|up|upwards|above|over|higher)|upwards)\b|\+|minimum\b"
    r"|at least\b)"
)
# "over $900 is too much", "under $500? no thanks": rejected or made conditional afterwards
REJECTED_AFTER = re.compile(
    r" ?[,?]? ?(?:(?:which |that )?(?:is|are|would be|will be|'s) "
    r"(?:(?:way|far|just|simply|a bit) )?"
    r"(?:too (?:much|expensive|pricey|costly|high|steep|dear|cheap|heavy|big|small)"
    r"|out\b|not (?:ok|okay|enough|an option|possible|acceptable|affordable|for me)|a no\b)"
    r"|(?:is|would|will|does)(?:n't| not) (?:an option|ok|okay|work|do)\b"
    r"|no thanks|forget (?:it|that)|i (?:won't|will not) (?:buy|take|get|want)|i'm out)"
)
# the amount is the subject of what follows ("under $900 won't cut it"): a judgement of it
JUDGED_AFTER = re.compile(
    r" (?:(?:ones|laptops?|stuff) )?(?:is|are|was|were|has|have|had|will|won't|would|wouldn't"
    r"|does|doesn't|do|don't|isn't|aren't|can't|sounds?|seems?|feels?)\b"
    r"(?<! do(?=[ ?.!]*$))(?! (?:fine|ok|okay|good|great|perfect|ideal|enough|my|the|to|you)\b"
    r"| be (?:fine|ok|okay|good|great|nice|ideal|perfect)\b)"
)
# the limit itself is negated: "not limited to", "no need to stay under", "isn't capped at"
LIFTED_BEFORE = re.compile(
    r"\b(?:no|not|isn't|aren't|don't|doesn't|won't)\b"
    r"(?:(?!over|above|more|beyond|past|exceed)[^.,;!?]){0,30}"
    r"\b(?:stay|limit(?:ed)?|cap(?:ped)?|max(?:imum)?|restrict(?:ed)?|stick)\b[^.,;!?]{0,20}$"
)
# someone else's money, or money already gone: a bare amount after these is no limit
HISTORY_BEFORE = re.compile(
    r"\b(?:spent|paid|cost me|(?:one|it|laptop|phone|monitor) cost|saw (?:one|it) (?:for|at))"
    r"(?: (?:about|around|like|only|just))* ?$"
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
