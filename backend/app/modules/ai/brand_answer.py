"""The bare answer to "Should I leave out X?" (`templates.ask_brand`)."""

from __future__ import annotations

import re
from enum import Enum


class Answer(Enum):
    LEAVE_OUT = "leave_out"
    INCLUDE = "include"
    NO = "no"  # not left out, and the results are not limited to it either


_IT = r"(?: (?:it|them|that|those|both|that one|that brand|those brands))?"
_OUT = (
    rf"(?:leave{_IT} out|left out|exclude{_IT}|excluded|without (?:it|them)|drop{_IT}|skip{_IT}"
    rf"|remove{_IT}|no {_IT.strip()}|out)"
)
_IN = rf"(?:include{_IT}|included|keep{_IT}(?: in)?|leave{_IT} in)"
_YES = r"(?:yes|yeah|yep|yup|sure|ok|okay|correct|please do|do)"
_NO = r"(?:no|nope|nah|don't|do not)"
_END = r"(?: (?:please|thanks|thank you))*(?= *(?:$|[.,;!?]))"
_START = r"^[ \"']*"
ANSWERS = (
    (re.compile(rf"{_START}(?:(?:{_YES}|{_NO})[ ,.!]+)?(?:please )?{_IN}{_END}"), Answer.INCLUDE),
    (
        re.compile(rf"{_START}(?:{_YES}[ ,.!]+)?(?:please )?{_OUT}{_END}"),
        Answer.LEAVE_OUT,
    ),
    (re.compile(rf"{_START}{_YES}{_END}"), Answer.LEAVE_OUT),
    (re.compile(rf"{_START}{_NO}{_END}"), Answer.NO),
)


def read_answer(text: str) -> Answer | None:
    """`text` is prepared. Only an answer at the start of the message counts; what follows a
    punctuation mark is read as usual."""
    return next((answer for pattern, answer in ANSWERS if pattern.match(text)), None)
