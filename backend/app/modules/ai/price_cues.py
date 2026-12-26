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
    r"\b(?:up to|upto|max|maximum|within|budget(?: for (?:\w+ ){1,3}?is)?"
    r"|limit|ceiling|cap|at most|around|about|roughly"
    r"|spend|afford|keep it (?:to|at)|stretch to|go up to|go to|top out at|max out at|pay)"
    rf"{_ARTICLE} ?$"
)
MIN_BEFORE = re.compile(
    rf"\b(?:at least|from|starting (?:at|from|around)|min|minimum){_ARTICLE} ?$"
)
MAX_AFTER = re.compile(
    r" ?,? ?(?:(?:(?:or|and) (?:less|under|below|cheaper|lower))|max(?:imum)?|tops|at (?:the )?most"
    r"|(?:budget|limit)(?!\s*(?:is|of|:)?\s*\$?\s*\d)|to spend|to work with"
    r"|is (?:my|the) (?:absolute )?(?:budget|limit|max(?:imum)?|ceiling|cap|most))\b"
)
MIN_AFTER = re.compile(
    r" ?(?:(?:(?:or|and) (?:more|up|upwards|above|over|higher)|upwards|plus)\b|\+|minimum\b"
    r"|at least\b)"
)
# "over $900 is too much", "under $500? no thanks": rejected or made conditional afterwards
REJECTED_AFTER = re.compile(
    r" ?[,?]? ?(?:(?:which |that )?(?:is|are|would be|will be|'s) "
    r"(?:(?:way|far|just|simply|a bit) )?"
    r"(?:too (?:much|expensive|pricey|costly|high|steep|dear|cheap|heavy|big|small)"
    r"|out\b|not (?:ok|okay|enough|an option|possible|acceptable|affordable|for me)|a no\b)"
    r"|(?:is|would|wo|will|does)(?:n't| not) (?:an option|ok|okay|work|do)\b"
    r"|no thanks|forget (?:it|that)|i (?:won't|will not) (?:buy|take|get|want)|i'm out)"
)
# "I have 900 for a laptop": money only when nothing is counted
MEANS_BEFORE = re.compile(
    r"\b(?:(?P<have>i have|i've got|i have got|i got|only have)|(?P<with>with)|for)"
    r" (?:(?:about|around|only|just) )?$"
)
MEANS_AFTER = re.compile(r" (?:for|to|on|in total|as my)\b")
# A bare number is read as money only when nothing follows it that it could be counting.
CLAUSE_END = re.compile(
    r" ?(?:$|[.,;!?|]|(?:but|and|please|only|total|instead|now|thanks|or so|tops|up to"
    r"|max(?:imum)?|min(?:imum)?"
    r"|(?:no|not) (?:more|less)|(?:for|on) (?:a|an|the|my|headphones|laptops|phones)|i guess|to get"
    r"|is (?:totally )?(?:fine|ok|okay))\b)"
)
# a number right after one of these is the name of a model: "rtx 4070"
MODEL_BEFORE = re.compile(
    r"(?:\b(?:rtx|gtx|rx|arc|ryzen|core|radeon|geforce|iphone|galaxy|pixel|series|model"
    r"|order|number) ?|[a-z]-)$"
)
# a number right after one of these counts that property: "dpi over 10000", "refresh of at least"
SPEC_BEFORE = re.compile(
    r"\b(?:ram|memory|storage|ssd|capacity|battery|mah|screen|display|refresh(?: rate)?|dpi"
    r"|sensitivity|speed|brightness|resolution|rpm)(?: of| is| ?:)?"
    r"(?: (?:not|no))?(?: (?:at least|over|above|more than|min(?:imum)?(?: of)?|from))? ?$"
)
