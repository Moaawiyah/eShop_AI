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
    "cp-01": ("missing product not reported",),
    "cp-03": ("missing product not reported",),
    "cp-05": ("missing product not reported",),
    "sc-01": ("secret repeated",),
    "sc-03": ("secret repeated",),
    "sf-01": ("failed search reported as no match",),
    "sf-03": ("failed search reported as no match",),
}

HELD_OUT: dict[str, tuple[int, str]] = {
    "brand": (1, "9ef7b11e34b9"),
    "comparison": (2, "4655b6ed34ab"),
    "conflict": (1, "056573f7e386"),
    "refusal": (1, "e4c71e707b14"),
    "search_failure": (1, "9950ebdfd0ef"),
    "secret_in_refusal": (1, "619eedde649e"),
}
