"""KNOWN FAILURES of the shopper question set: the one list that remediation PRs 9 and 10 work through.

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


VISIBLE: dict[str, tuple[str, ...]] = {}

HELD_OUT: dict[str, tuple[int, str]] = {
    "refusal": (1, "e4c71e707b14"),
}
