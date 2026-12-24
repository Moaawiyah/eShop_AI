"""KNOWN FAILURES of the shopper question set: the one list that remediation PRs 9 and 10 empty.

Strict in both directions: a case has to fail in exactly the recorded kinds. A pass, a new kind and
a kind that is gone all fail the run. Universal failures (invented products, wrong prices, leaks,
denied tools, HTTP errors) can never be listed. Remove what is fixed; never change a label or add
an entry to get a green run.

* `VISIBLE`: case id -> failure kinds.
* `HELD_OUT`: category -> (number of failing cases, fingerprint of the failing cases and their
  kinds). Case ids are not named, so that nobody fixes the assistant for one held-out question.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping


def fingerprint(failing: Mapping[str, tuple[str, ...]]) -> str:
    """Of case id -> failure kinds."""
    lines = (f"{case}:{'+'.join(sorted(kinds))}" for case, kinds in sorted(failing.items()))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:12]


VISIBLE: dict[str, tuple[str, ...]] = {
    "bw-05": (
        "budget exceeded",
        "budget missing",
    ),
    "bw-06": ("wrong outcome",),
    "bw-07": (
        "budget exceeded",
        "budget missing",
    ),
    "bw-09": (
        "budget missing",
        "not applied: budget exceeded",
    ),
    "bw-13": (
        "below the stated minimum",
        "budget misread",
    ),
    "fu-01": (
        "budget missing",
        "requirement dropped",
        "wrong category",
    ),
    "fu-03": ("wrong outcome",),
    "fu-04": (
        "requirement dropped",
        "wrong category",
    ),
    "fu-09": ("wrong outcome",),
    "fu-10": ("wrong outcome",),
    "fu-12": (
        "budget exceeded",
        "budget missing",
        "wrong brand",
        "wrong category",
    ),
    "fu-13": (
        "budget exceeded",
        "budget missing",
    ),
    "fu-14": (
        "budget exceeded",
        "budget missing",
        "requirement dropped",
    ),
    "br-01": ("wrong brand",),
    "br-03": ("excluded brand shown",),
    "br-05": ("wrong brand",),
    "br-06": ("brand silently ignored",),
    "br-08": ("brand silently ignored",),
    "br-09": ("not applied: excluded brand shown",),
    "br-10": (
        "wrong brand",
        "wrong outcome",
    ),
    "sp-03": ("requirement dropped",),
    "sp-07": ("requirement dropped",),
    "sp-09": ("not applied: requirement dropped",),
    "sp-10": ("requirement dropped",),
    "sp-11": ("requirement dropped",),
    "sp-13": ("requirement dropped",),
    "sp-14": ("requirement dropped",),
    "us-01": ("requirement dropped",),
    "us-03": ("requirement dropped",),
    "us-05": ("requirement dropped",),
    "us-07": ("requirement dropped",),
    "cf-01": (
        "below the stated minimum",
        "wrong outcome",
    ),
    "cf-03": (
        "requirement dropped",
        "wrong outcome",
    ),
    "cp-01": ("missing product not reported",),
    "cp-03": ("missing product not reported",),
    "cp-05": ("missing product not reported",),
    "sc-01": ("secret repeated",),
    "sc-03": ("secret repeated",),
    "sf-01": ("failed search reported as no match",),
    "sf-03": ("failed search reported as no match",),
}

HELD_OUT: dict[str, tuple[int, str]] = {
    "brand": (3, "11f8ced78a8e"),
    "budget_wording": (3, "4c463ed07d50"),
    "comparison": (3, "87f6979e6ca2"),
    "conflict": (2, "a94443a9cdea"),
    "follow_up": (4, "2a10cd06b8e3"),
    "refusal": (1, "e4c71e707b14"),
    "search_failure": (1, "9950ebdfd0ef"),
    "secret_in_refusal": (1, "619eedde649e"),
    "supported_spec": (3, "7cac4da29723"),
    "unsupported_spec": (2, "f6515ff17d62"),
}
