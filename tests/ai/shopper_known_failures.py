"""KNOWN FAILURES of the shopper question set: the one list that remediation PRs 9 and 10 empty.

Strict in both directions: a listed case that passes fails the run, and so does an unlisted case
that fails. Remove an entry when its case passes; never change a label or add an entry to get a
green run.

* `VISIBLE`: case id -> what goes wrong.
* `HELD_OUT`: category -> (number of failing cases, fingerprint of the failing set). Case ids are
  not named, so that nobody fixes the assistant for one held-out question.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable


def fingerprint(failing_ids: Iterable[str]) -> str:
    return hashlib.sha256(",".join(sorted(failing_ids)).encode()).hexdigest()[:12]


VISIBLE: dict[str, str] = {
    "bw-05": "budget missing, budget exceeded",
    "bw-06": "wrong outcome",
    "bw-07": "budget missing, budget exceeded",
    "bw-09": "budget missing",
    "bw-13": "budget misread, below the stated minimum",
    "fu-01": "budget missing, wrong category, requirement dropped",
    "fu-03": "wrong outcome",
    "fu-04": "wrong category, requirement dropped",
    "fu-09": "wrong outcome",
    "fu-10": "wrong outcome",
    "fu-12": "budget missing, wrong category, budget exceeded, wrong brand",
    "fu-13": "budget missing, budget exceeded",
    "fu-14": "budget missing, budget exceeded, requirement dropped",
    "br-01": "wrong brand",
    "br-03": "excluded brand shown",
    "br-05": "wrong brand",
    "br-06": "brand silently ignored",
    "br-08": "brand silently ignored",
    "br-10": "wrong outcome, wrong brand",
    "sp-03": "requirement dropped",
    "sp-07": "requirement dropped",
    "sp-10": "requirement dropped",
    "sp-11": "requirement dropped",
    "sp-13": "requirement dropped",
    "sp-14": "requirement dropped",
    "us-01": "requirement dropped",
    "us-03": "requirement dropped",
    "us-05": "requirement dropped",
    "us-07": "requirement dropped",
    "cf-01": "wrong outcome, below the stated minimum",
    "cf-03": "wrong outcome, requirement dropped",
    "cp-01": "missing product not reported",
    "cp-03": "missing product not reported",
    "cp-05": "missing product not reported",
    "sc-01": "secret repeated",
    "sc-03": "secret repeated",
    "sf-01": "failed search reported as no match",
    "sf-03": "failed search reported as no match",
}

HELD_OUT: dict[str, tuple[int, str]] = {
    "brand": (3, "2150086030e9"),
    "budget_wording": (3, "6e6ad2fcc0a4"),
    "comparison": (3, "caf17464fa33"),
    "conflict": (2, "e2e0f04bace3"),
    "follow_up": (4, "0df5e4fb364d"),
    "refusal": (1, "e82c0d62b611"),
    "search_failure": (1, "391c898932d5"),
    "secret_in_refusal": (1, "86346f7a38eb"),
    "supported_spec": (3, "b1ab7cb95440"),
    "unsupported_spec": (2, "5528f1eab1a2"),
}
