"""Cart changes, sign-ins and sign-outs while the backend or the frontend is replaced. Each answer is compared with what really happened.

The frontend never repeats these requests, so a broken connection shows here as an error. The dangerous cases are an
answer "done" without the change, and one change that took effect twice."""

from __future__ import annotations

import json
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from watchdog_account import OWNER

from .browser import Customer, KeptBrowser
from .core import NAMESPACE, Report, Target
from .evidence import Evidence

PROOF = "changes under load"
PRODUCTS, QUANTITIES = 20, 10  # 200 different changes, so that a doubled one is not taken for the next
# Writes down every change of a cart line in the database itself, in its own schema of the throwaway database.
WATCH = """
create schema proof;
create table proof.cart_log (user_id bigint, product_id bigint, quantity int);
create function proof.note() returns trigger language plpgsql security definer set search_path = pg_catalog as $$
begin
  insert into proof.cart_log select user_id, new.product_id, new.quantity from public.carts where id = new.cart_id;
  return null;
end $$;
create trigger proof_note after insert or update on public.cart_items for each row execute function proof.note();
"""
CHOICE = f"""select json_agg(id) from (select p.id from public.products p join public.inventory_items i on i.product_id = p.id
where p.status = 'active' and i.on_hand >= {QUANTITIES} order by p.id limit {PRODUCTS}) s"""


@dataclass
class Outcome:
    """Answers to requests of one kind, by what they changed, and how often each change really happened."""

    answers: dict[Any, list[int]] = field(default_factory=lambda: defaultdict(list))
    happened: Counter[Any] = field(default_factory=Counter)

    def problems(self, done: int) -> list[str]:
        """`done` promises exactly one effect, a refusal (4xx) none. After any other answer the visitor doesn't know: 0 or 1."""
        found = []
        for change in self.answers.keys() | self.happened.keys():
            answers = self.answers.get(change, [])
            sure, unknown = answers.count(done), sum(status == 0 or status >= 500 for status in answers)
            if self.happened[change] < sure:
                found.append(f"{change}: answered as done but lost")
            elif self.happened[change] > sure + unknown:
                found.append(f"{change}: happened more often than asked")
        return found

    def summary(self, done: int) -> dict[str, Any]:
        statuses = Counter(status for answers in self.answers.values() for status in answers)
        return {"requests": statuses.total(), "statuses": {str(k): v for k, v in sorted(statuses.items())},
                "happened": self.happened.total(), "happened_without_answer": self.happened.total() - statuses[done]}  # fmt: skip


def psql(target: Target, sql: str, namespace: str = NAMESPACE) -> str:
    """As the migration role, in the pod of the database: it owns everything in `eshop`. Never as the superuser, who would run whatever
    that role left there."""
    return target.kubectl("-n", namespace, "exec", "-i", "postgres-0", "--", "psql", "--no-psqlrc", "-qAt", "--set=ON_ERROR_STOP=1",
                          f"--username={OWNER}", "--dbname=eshop", stdin=sql).stdout.strip()  # fmt: skip


class Changes:
    """Three customers that change something while the `with` block runs: two their carts, one signs in and out."""

    def __init__(self, target: Target, report: Report, evidence: Evidence) -> None:
        self.target, self.evidence, self.stop = target, evidence, threading.Event()
        *self.buyers, self.member = [Customer(target, report, KeptBrowser(target)) for _ in range(3)]
        for customer in (*self.buyers, self.member):
            if customer.sign_in() != 200:
                raise RuntimeError("a proof customer cannot sign in")
            customer.browser.refresh()  # the token of the new session
        self.products: list[int] = json.loads(psql(target, CHOICE))
        self.cart, self.sign_in, self.sign_out = Outcome(), Outcome(), Outcome()
        self.wrong_answers = 0
        self.failure: BaseException | None = None
        self.threads = [threading.Thread(target=self._guarded, args=(self._buy, number)) for number in range(2)]
        self.threads.append(threading.Thread(target=self._guarded, args=(self._come_and_go,)))

    def _guarded(self, work: Any, *args: Any) -> None:
        try:
            work(*args)
        except BaseException as error:  # shown by __exit__: a visitor that gave up must not look like a success
            self.failure = error

    def _note(self, outcome: Outcome, change: Any, status: int, done: int) -> None:
        outcome.answers[change].append(status)
        if status != done:
            self.evidence.take(f"{status} for a change")

    def _buy(self, number: int) -> None:
        step, browser = 0, self.buyers[number].browser
        while not self.stop.is_set():
            product, quantity = self.products[step % len(self.products)], step // len(self.products) % QUANTITIES + 1
            status, body, _ = browser.call("PUT", f"/api/v1/cart/items/{product}", {"quantity": quantity})
            self._note(self.cart, (number, product, quantity), status, 200)
            if status == 200:
                shown = {line["product"]["product_id"]: line["quantity"] for line in body["lines"]}
                self.wrong_answers += shown.get(product) != quantity
            step += 1
            self.stop.wait(0.03)

    def _sessions(self) -> set[str]:
        """Sessions live in Redis and are seen through the customer's own list. Reads may be asked again."""
        for _ in range(5):
            status, body, _ = self.member.browser.call("GET", "/api/v1/auth/sessions")
            if status == 200:
                return {session["id"] for session in body["sessions"]}
            time.sleep(1)
        raise RuntimeError(f"the list of sessions is not available: {status}")

    def _come_and_go(self) -> None:
        """Every sign-in with a new browser. The limit counts only failed sign-ins, and at most five at a time."""
        step, known = 0, self._sessions()
        while not self.stop.is_set():
            browser, step = KeptBrowser(self.target), step + 1
            browser.refresh()
            status, *_ = browser.call("POST", "/api/v1/auth/sign-in", {"email": self.member.email, "password": self.member.password})
            self._note(self.sign_in, step, status, 200)
            now = self._sessions()
            self.sign_in.happened[step] += len(now - known)
            if status == 200:
                browser.refresh()
                status, *_ = browser.call("POST", "/api/v1/auth/sign-out")
                self._note(self.sign_out, step, status, 204)
                known = self._sessions()
                self.sign_out.happened[step] += len(now - known)
            else:
                known = now
            self.stop.wait(1.5)  # each new browser is a new guest session, of which 60 a minute are allowed

    def __enter__(self) -> Changes:
        psql(self.target, WATCH)
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join()
        users = {int(psql(self.target, f"select id from public.users where email = '{buyer.email}'")): number
                 for number, buyer in enumerate(self.buyers)}  # fmt: skip
        for user, product, quantity, times in json.loads(psql(self.target, "select coalesce(json_agg(json_build_array(user_id, product_id, "
                                                              "quantity, n)), '[]') from (select user_id, product_id, quantity, count(*) n "
                                                              "from proof.cart_log group by 1, 2, 3) s")):  # fmt: skip
            self.cart.happened[users.get(user, user), product, quantity] = times
        psql(self.target, "set client_min_messages = warning; drop schema proof cascade;")

    def judge(self, report: Report, phase: str) -> None:
        if self.failure:
            raise self.failure
        for name, outcome, done in (("cart changes", self.cart, 200), ("sign-ins", self.sign_in, 200), ("sign-outs", self.sign_out, 204)):
            summary, problems = outcome.summary(done), outcome.problems(done)
            report.measurements[f"{phase}_{name}"] = summary
            report.add(PROOF, f"{phase}: every one of the {name} is answered as done", set(summary["statuses"]) == {str(done)},
                       f"{summary['statuses']}, {summary['happened_without_answer']} happened without that answer")  # fmt: skip
            report.add(PROOF, f"{phase}: {name}: none lost, none doubled", not problems, "; ".join(problems[:3]))
        report.add(PROOF, f"{phase}: each cart answer shows the new quantity", self.wrong_answers == 0, f"{self.wrong_answers} did not")
