"""Whether each mail arrives exactly once. Counting is not enough: one lost and one doubled mail give the right number. Every mail of the
shop has a text of its own (a new link, or a numbered name, work.py), so two equal ones are one that was sent twice."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from cluster_proofs.changes import psql
from cluster_proofs.core import Report, Target, wait_until

TITLES = {"password_reset": "Reset your eShop password", "password_changed": "Your eShop password was changed"}
STORED = """select coalesce(json_agg(json_build_array(n.id, u.email, n.template, n.status)), '[]') from notifications n
    join users u on u.id = n.user_id where n.channel = 'email'"""
INBOX = "http://127.0.0.1:8025/api/v1/"
Kind = tuple[str, str]  # address and title


@dataclass(frozen=True)
class Mails:
    """At one moment: what the database says, and what is in Mailpit (without the alerts, which arrive there too)."""

    stored: dict[int, tuple[Kind, str]]  # notification -> kind, state
    arrived: dict[str, Kind]  # ID in Mailpit -> kind

    def waiting(self) -> int:
        return sum(state == "pending" for _, state in self.stored.values())


class Post:
    def __init__(self, target: Target, namespace: str) -> None:
        self.target, self.namespace = target, namespace

    def fetch(self, *paths: str) -> str:
        return self.target.kubectl("-n", self.namespace, "exec", "deployment/mailpit", "--", "wget", "-qO-", *(INBOX + path for path in paths)).stdout

    def inbox(self) -> list[tuple[str, Kind]]:
        found = json.loads(self.fetch("messages?limit=500"))
        if found["total"] >= 500:
            raise RuntimeError("Mailpit keeps 500 mails and has dropped some, so they cannot be compared")
        return [(m["ID"], (",".join(to["Address"] for to in m["To"] or []), m["Subject"])) for m in found["messages"]]

    def now(self) -> Mails:
        rows = json.loads(psql(self.target, STORED, self.namespace))
        return Mails({number: ((email, TITLES.get(template, template)), state) for number, email, template, state in rows},
                     {name: kind for name, kind in self.inbox() if kind[1] in TITLES.values()})  # fmt: skip

    def texts(self, names: list[str]) -> dict[str, str]:
        """ID -> hash of the text. The links in it are secrets, so nothing else leaves this function."""
        if not all(re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in names):
            raise RuntimeError("Mailpit gave an unexpected ID")
        found, decoder = {}, json.JSONDecoder()
        for start in range(0, len(names), 50):
            rest = self.fetch(*(f"message/{name}" for name in names[start : start + 50])).strip()
            while rest:
                message, end = decoder.raw_decode(rest)
                found[message["ID"]], rest = hashlib.sha256(message["Text"].encode()).hexdigest(), rest[end:].lstrip()
        if set(found) != set(names):
            raise RuntimeError("Mailpit did not return every mail")
        return found


def problems(before: Mails, after: Mails, texts: dict[str, str], accepted: Counter[Kind], unclear: Counter[Kind]) -> list[str]:
    """Every accepted request gives one mail, one without a clear answer at most one, and each mail arrives once."""
    new = [row for number, row in after.stored.items() if number not in before.stored]
    states = Counter(state for _, state in new if state != "sent")
    found = [f"{count} mails {state}" for state, count in sorted(states.items())]
    if any(after.stored.get(number) != row for number, row in before.stored.items()):
        found.append("an older mail changed")
    stored, arrived, different = Counter(kind for kind, _ in new), Counter[Kind](), Counter[Kind]()
    seen: set[tuple[Kind, str]] = set()
    for name, kind in after.arrived.items():
        if name not in before.arrived:
            arrived[kind] += 1
            different[kind] += (kind, texts[name]) not in seen
            seen.add((kind, texts[name]))
    for email, title in sorted(stored | arrived | accepted | unclear):
        kind = email, title
        if not accepted[kind] <= stored[kind] <= accepted[kind] + unclear[kind]:
            found.append(f"'{title}': {accepted[kind]} accepted and {unclear[kind]} unclear requests of one customer, but {stored[kind]} stored")
        if twice := arrived[kind] - different[kind]:
            found.append(f"'{title}': {twice} arrived more than once")
        if different[kind] != stored[kind]:
            found.append(f"'{title}': {stored[kind]} stored, but {different[kind]} different ones arrived")
    return found


def prove(now: Callable[[], Mails], texts: Callable[[list[str]], dict[str, str]], report: Report, proof: str, before: Mails,
          accepted: Counter[Kind], unclear: Counter[Kind], seconds: float) -> None:  # fmt: skip
    wait_until(lambda: now().waiting() <= before.waiting(), seconds, 2)
    after = now()
    new = [name for name in after.arrived if name not in before.arrived]
    contents = texts(new)
    found = problems(before, after, contents, accepted, unclear)
    counts = {"accepted": accepted.total(), "unclear": unclear.total(), "sent": len(after.stored.keys() - before.stored.keys()),
              "arrived": len(new), "different": len({(after.arrived[name], contents[name]) for name in new})}  # fmt: skip
    report.measurements[f"{proof}: mails"] = counts
    text = ", ".join(f"{count} {name}" for name, count in counts.items())
    report.add(proof, "each mail arrives exactly once", accepted.total() > 0 and not found, "; ".join([*found[:3], text]))
