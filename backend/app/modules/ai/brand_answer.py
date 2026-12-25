"""The bare answer to "Should I leave out X?" (`templates.ask_brand`)."""

from __future__ import annotations

import re
from enum import Enum


class Answer(Enum):
    LEAVE_OUT = "leave_out"
    INCLUDE = "include"
    NO = "no"  # not left out, and the results are not limited to it either


_IT = r"(?: (?:it|them|that|those|both|that one|that brand|those brands))?"
_NAMED = _IT.removesuffix("?")
_OUT = (
    rf"(?:leave{_IT} out|left out|exclude{_IT}|excluded|without (?:it|them)|drop{_IT}|skip{_IT}"
    rf"|remove{_IT}|out)"
)
_IN = rf"(?:include{_IT}|included|keep{_IT}(?: in)?|leave{_IT} in)"
_NOT = r"(?:i )?(?:don't|dont|do not)"
_YES = r"(?:yes|yeah|yep|yup)"
_WEAK_YES = r"(?:sure|ok|okay|correct|please do|do)"  # often opens a new request: "ok, show me ..."
_NO = r"(?:no|nope|nah)"
_END = r"(?: (?:please|thanks|thank you))*(?= *(?:$|[.,;!?]))"
_ALL = r"[ ,]*(?:please|thanks|thank you)?[ .!]*$"
_LEAD = rf"^[ \"']*(?:(?:{_YES}|{_WEAK_YES}|{_NO})[ ,.!]+)?(?:please )?"
_START = r"^[ \"']*"
# What is said about "it" decides, whatever yes or no came before; a bare yes or no comes last.
ANSWERS = (
    (re.compile(rf"{_LEAD}{_NOT} {_OUT}{_END}"), Answer.NO),
    (re.compile(rf"{_LEAD}{_NOT} (?:{_IN}|(?:want|like|show){_NAMED}){_END}"), Answer.LEAVE_OUT),
    (re.compile(rf"{_LEAD}{_IN}{_END}"), Answer.INCLUDE),
    (re.compile(rf"{_LEAD}{_OUT}{_END}"), Answer.LEAVE_OUT),
    (re.compile(rf"{_START}(?:{_YES}{_END}|{_WEAK_YES}{_ALL})"), Answer.LEAVE_OUT),
    (re.compile(rf"{_START}(?:{_NO}{_END}|{_NOT}{_ALL})"), Answer.NO),
)


def read_answer(text: str) -> Answer | None:
    """`text` is prepared. Only an answer at the start of the message counts; what follows a
    punctuation mark is read as usual."""
    return next((answer for pattern, answer in ANSWERS if pattern.match(text)), None)
