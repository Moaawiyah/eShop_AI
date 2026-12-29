"""What the worker has to do while something fails: mails that customers ask for, a pile of queued mails, a running import."""

from __future__ import annotations

import time
from collections import Counter

from cluster_proofs.browser import Browser
from cluster_proofs.changes import psql
from cluster_proofs.core import Target

from .books import Books
from .imports import Import
from .ledger import unclear
from .mails import TITLES, Kind
from .shoppers import AGAIN, Answer, Shoppers

PILE = 150  # Mailpit keeps 500 mails, and those about alerts arrive there too
ASKS = 2  # an account may ask five times an hour, an address twenty times
RESET = "/api/v1/auth/password-reset/request"
QUEUE = """with new as (insert into notifications (user_id, channel, template, status, data, recipient)
    select u.id, 'email', 'password_changed', 'pending', jsonb_build_object('name', 'Proof ' || n), u.email from
    (select id, email from users where email = '{email}') u, generate_series(1, {count}) n returning id)
    insert into jobs (job_type, payload, status, attempts, max_attempts, run_at)
    select 'send_notification', json_build_object('notification_id', id), 'queued', 0, 5, now() from new"""


class Work:
    def __init__(self, target: Target) -> None:
        self.target = target
        self.running: Import | None = None
        self.accepted, self.unclear = Counter[Kind](), Counter[Kind]()  # requests for a mail
        self.open: list[str] = []
        self.pile = False
        self.answers: list[Answer] = []

    def start(self, kind: str, books: Books, staff: tuple[str, str]) -> None:
        """Returns while the import is at work."""
        self.pile = kind == "import"
        if kind:
            self.running = Import(self.target, books, staff)

    def ask(self, email: str) -> bool:
        """A visitor without a session: the threads of the customers use their own browsers."""
        browser = Browser(self.target)
        browser.refresh()
        if not browser.csrf:
            return False  # nothing was asked for
        status, _, _ = browser.call("POST", RESET, {"email": email})
        self.answers.append(Answer(time.monotonic(), status, "POST", RESET))
        if status != 202 and not unclear(status):
            raise RuntimeError(f"a password reset was refused: HTTP {status}")
        (self.accepted if status == 202 else self.unclear)[email, TITLES["password_reset"]] += 1
        return status == 202

    def ask_for_mails(self, shoppers: Shoppers) -> None:
        """Once while it is broken; who gets no clear answer asks again afterwards. Those who ask change, because of the limit."""
        self.answers = shoppers.aside
        people = [person.customer.email for person in sorted(shoppers.people, key=lambda person: person.mails)[:ASKS]]
        for person in shoppers.people:
            person.mails += person.customer.email in people
        self.open += [email for email in people if not self.ask(email)]
        if self.pile:
            psql(self.target, QUEUE.format(email=people[0], count=PILE))
            self.accepted[people[0], TITLES["password_changed"]] += PILE

    def finish(self) -> None:
        end = time.monotonic() + 60
        while self.open and time.monotonic() < end:
            self.open = [email for email in self.open if not self.ask(email)]
            time.sleep(AGAIN if self.open else 0)
        if self.open:
            raise RuntimeError("a customer could not ask for a mail after the recovery")
