"""What must never be in the metrics (condition 6 of the owner, docs/SECURITY.md 16.1), and how it is searched for in a real answer.

It finds every identifier of the shop with a known form, and random text by its look. It can't find an ID that looks like a word or a
short number: against those the contract lists every allowed value (backend/app/core/telemetry/catalog.py).

Search saved answers again, for example after the search has changed:
    cd scripts && python3 -m monitoring.metrics_private ../.cluster/eshop/metrics-answers/*.txt"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from chart_checks.render import REPO

ORDERS = REPO / "backend" / "app" / "modules" / "orders" / "domain.py"
MARK = "quokka"
# One invented example of each kind. The proof adds it to the real answer, and the search has to find it.
PLANTED = {
    "address": "somebody@example.com",
    "UUID": "c0ffee1a-0b2c-4d3e-8f4a-5b6c7d8e9fab",
    "token": "kJd-xQmZpTnWcRbYvLsHgA",
    "short token": "kJdxQmZpTnW",
    "token in small letters": "kjdxqmzptnwcrbyvlshgafue",
    "order number": "ES-QKZJXWVTRM",
    "tracking number": "SIM000000012345",
    "payment reference": "SIM-ABCDEFABCDEF",
    "recovery code": "QKZJ-XWVT-RMNB-HGFD",
    "worker name": "worker-7-ab12cd",
}


def order_number() -> str:
    """The form of an order number as the shop itself defines it."""
    found = re.search(r'^ORDER_NUMBER_PATTERN = r"\^(.+)\$"$', ORDERS.read_text(encoding="utf-8"), re.M)
    if not found:
        raise RuntimeError(f"no ORDER_NUMBER_PATTERN in {ORDERS.name}")
    return found[1]


KNOWN = re.compile(
    "|".join(
        (
            order_number(),
            r"[0-9a-f]{8}(?:-?[0-9a-f]{4}){3}-?[0-9a-f]{12}",  # UUID, with or without hyphens
            r"(?:[A-Z2-7]{4}-){3}[A-Z2-7]{4}",  # recovery code
            r"-\d+-[0-9a-f]{6}\b",  # worker: host, process, random end
            r"[0-9a-f]{12}|\d{5}",  # payment reference, hash, trace; tracking number, any long number
        )
    ),
    re.I,
)


def random_looking(value: str) -> bool:
    """Random text without a known form. The longest word of the contract has 14 letters, and only `Inf` mixes large and small ones."""
    mixed = any(re.search("[a-z]", run) and re.search("[A-Z]", run) for run in re.findall(r"[\w+/=-]{10,}", value))
    with_digits = any(re.search("[A-Za-z]", run) and re.search(r"\d", run) for run in re.findall(r"[A-Za-z\d]{10,}", value))
    return mixed or with_digits or bool(re.search(r"[A-Z\d]{10}|[a-z\d]{16}", value))


def unusual(text: str) -> list[str]:
    """Label values that look like an address, a question or an ID instead of a fixed word or a route template."""
    values = set(re.findall(r'="((?:[^"\\]|\\.)*)"', text))
    return [value for value in values if not re.fullmatch(r"[\w./{}+ -]{1,80}", value) or KNOWN.search(value) or random_looking(value)]


def private(text: str, known: list[str]) -> dict[str, int]:
    """How much there is of what must never be in an answer. Counts only: a finding is not shown."""
    return {"marker": text.lower().count(MARK), "Secret": sum(text.count(value) for value in known), "address or ID": len(unusual(text))}


def save(folder: Path, job: str, text: str, known: list[str]) -> Path | None:
    """Keeps an answer, so that a later search can be repeated on it. Never with a Secret in it, or unread, or without knowing the Secrets."""
    file = folder / f"{job}.txt"
    file.unlink(missing_ok=True)
    if not text or not known or private(text, known)["Secret"]:
        return None
    folder.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(text)
    return file


def main(files: list[str]) -> int:
    """Searches saved answers again. Secrets are not known here; an answer with one was never saved."""
    good = bool(files)
    for name in files:
        text = Path(name).read_text(encoding="utf-8")
        found = {what: count for what, count in private(text, []).items() if what != "Secret"}
        read = "\neshop_" in f"\n{text}"
        good = good and read and not any(found.values())
        print(f"{Path(name).name}: {len(text)} characters, {'' if read else 'NO METRICS, '}" + ", ".join(f"{count} {what}" for what, count in found.items()))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
