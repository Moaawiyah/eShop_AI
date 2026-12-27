"""Rotation of the Secrets (SHOP-092) with the real script: complete, interrupted and repeated. The old value must
stop working, nobody may be locked out, and no mail may be lost when the sealing keys change."""

from __future__ import annotations

import json
import secrets as random
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import deploy
from .browser import Browser, totp
from .core import NAMESPACE, Report, Target, wait_until
from .platform import query
from .resources import load

PROOF = "rotation"
BACKEND = "deployment/backend"
# Tries a password from standard input; prints "accepted" or "refused".
POSTGRES = """
import psycopg, sys
try:
    psycopg.connect(host="postgres", dbname="eshop", user="eshop_app", password=sys.stdin.read()).close(); print("accepted")
except psycopg.OperationalError as error:
    print("refused" if "authentication failed" in str(error) else "other error")
"""
REDIS = """
import redis, sys
try:
    redis.Redis(host="redis", username="eshop_app", password=sys.stdin.read()).ping(); print("accepted")
except redis.AuthenticationError:
    print("refused")
"""


def rotate(target: Target, group: str, until: str = "") -> tuple[int, str]:
    """Runs the script; kills it as soon as it reports `until`. Exit code (negative when killed) and output."""
    command, environment = deploy.secrets_command(target, "--rotate", group)
    lines = []
    with subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as run:
        assert run.stdout
        for line in run.stdout:
            lines.append(line.strip())
            if until and until in line:
                run.kill()
                break
    return run.wait(), "; ".join(lines[-3:])


class Customer:
    def __init__(self, target: Target, report: Report) -> None:
        self.browser, self.password = Browser(target), f"proof {random.token_hex(16)} pass"
        report.private.add(self.password)
        self.email = f"proof-{random.token_hex(6)}@example.test"
        self.browser.refresh()
        self.browser.call("POST", "/api/v1/auth/register",
                          {"email": self.email, "display_name": "Proof", "password": self.password})  # fmt: skip

    def sign_in(self) -> int:
        self.browser.refresh()
        return self.browser.call("POST", "/api/v1/auth/sign-in", {"email": self.email, "password": self.password})[0]

    def ask_for_reset(self) -> int:
        self.browser.refresh()
        return self.browser.call("POST", "/api/v1/auth/password-reset/request", {"email": self.email})[0]


def mails(target: Target) -> dict[str, int]:
    """State of every mail in the database, and how many arrived in Mailpit."""
    text = query(target, "select coalesce(json_object_agg(status, n), '{}')::text from "
                         "(select status, count(*) n from notifications where channel = 'email' group by status) s")  # fmt: skip
    inbox = target.kubectl("-n", NAMESPACE, "exec", "deployment/mailpit", "--", "wget", "-qO-",
                           "http://127.0.0.1:8025/api/v1/messages?limit=1").stdout  # fmt: skip
    states: dict[str, int] = json.loads(text)
    return states | {"arrived": int(json.loads(inbox)["total"])}


def settled(target: Target, sent: int) -> bool:
    """No mail waits any more, and as many were sent as expected."""
    return wait_until(lambda: not mails(target).get("pending"), 90) and mails(target).get("sent", 0) == sent


def works(target: Target, customer: Customer) -> tuple[bool, str]:
    """Pages and sign-in, within 20 s: after a new Redis password the old backend pod still gets some requests
    for about 5 s while it stops, and answers 503 to everything that needs a session."""
    started = time.monotonic()
    outcome = (False, "")
    while not outcome[0] and time.monotonic() - started < 20:
        outcome = _works(target, customer)
        time.sleep(0 if outcome[0] else 2)
    return outcome[0], f"{outcome[1]}, after {time.monotonic() - started:.0f} s"


def _works(target: Target, customer: Customer) -> tuple[bool, str]:
    products = query(target, "select count(*) from products")
    pages = [Browser(target).call("GET", path)[0] for path in ("/", "/api/v1/products?page_size=1", "/api/v1/config/public-flags")]
    signed_in = customer.sign_in()
    return pages == [200] * 3 and signed_in == 200 and products not in ("", "0"), f"pages {pages}, sign-in {signed_in}, {products} products"


def visitors_during(target: Target, report: Report, group: str) -> tuple[int, str]:
    """A rotation under load. Its short interruption is measured, not judged: the guide names it."""
    finished = threading.Event()
    with ThreadPoolExecutor() as pool:
        visitors = pool.submit(load, target, finished)
        try:
            outcome = rotate(target, group)
        finally:
            finished.set()
        report.measurements[f"rotation_{group}"] = visitors.result()
    return outcome


def prove_password(target: Target, report: Report, group: str, probe: str, customer: Customer) -> None:
    secret, key = ("postgres-secrets", "POSTGRES_APP_PASSWORD") if group == "postgres" else ("redis-secrets", "REDIS_PASSWORD")
    # After the last Secret all of them agree again, but Redis and its users still run with the old password.
    cases = [("complete", "", False), ("interrupted and repeated", f"{secret}: updated", False)]
    if group == "redis":
        cases.append(("interrupted after the last Secret", "backend-secrets: updated", True))
    for name, until, agree in cases:
        old = deploy.secret_values(target)[secret][key]
        started = time.monotonic()
        code, output = rotate(target, group, until) if until else visitors_during(target, report, group)
        if until:
            report.add(PROOF, f"{group}, {name}: the script was killed halfway", code < 0, output)
            half = deploy.secret_values(target)
            same = half[secret][key] == half["backend-secrets"]["POSTGRES_PASSWORD" if group == "postgres" else key]
            report.add(PROOF, f"{group}, {name}: the Secrets really {'agreed' if agree else 'disagreed'} then", same == agree)
            plain = deploy.secrets(target)
            report.add(PROOF, f"{group}, {name}: plain `secrets` changes nothing and names the command",
                       plain.returncode == 1 and f"--rotate {group}" in plain.stderr, plain.stderr.strip()[-120:])  # fmt: skip
            code, output = rotate(target, group)
        seconds = time.monotonic() - started
        new = deploy.secret_values(target)[secret][key]
        answers = [target.python(BACKEND, probe, stdin=value).stdout.strip() for value in (old, new)]
        report.add(PROOF, f"{group}, {name}: only the new password works", code == 0 and answers == ["refused", "accepted"],
                   f"old {answers[0]}, new {answers[1]}, {seconds:.0f} s" if code == 0 else output)  # fmt: skip
        report.add(PROOF, f"{group}, {name}: the shop works", *works(target, customer))
        report.private |= {old, new}


def scale_worker(target: Target, replicas: int) -> None:
    target.kubectl("-n", NAMESPACE, "scale", "deployment/worker", f"--replicas={replicas}")
    target.kubectl("-n", NAMESPACE, "rollout", "status", "deployment/worker", "--timeout=180s")
    if replicas == 0:
        target.kubectl("-n", NAMESPACE, "wait", "--for=delete", "pod", "-l", "app.kubernetes.io/component=worker", "--timeout=90s")


def prove_keys(target: Target, report: Report, customer: Customer, staff: tuple[str, str]) -> None:
    """Mail waits in the queue with the old key, across a broken-off and a repeated rotation, and with the new key."""
    before = mails(target)
    customers = [Customer(target, report) for _ in range(3)]
    scale_worker(target, 0)
    asked = [person.ask_for_reset() for person in customers]
    code, output = rotate(target, "keys", "worker-secrets: updated")
    report.add(PROOF, "keys: the script was killed after the worker's Secret", code < 0, output)
    target.kubectl("-n", NAMESPACE, "delete", "pod", "-l", "app.kubernetes.io/component=backend", "--wait=true")
    target.kubectl("-n", NAMESPACE, "rollout", "status", BACKEND, "--timeout=180s")
    asked += [person.ask_for_reset() for person in customers]  # by a backend that restarted halfway
    code, output = rotate(target, "keys")
    asked += [person.ask_for_reset() for person in customers]
    waiting = mails(target).get("pending", 0)
    report.add(PROOF, "keys: repeating the rotation completes it", code == 0, output)
    scale_worker(target, 1)
    wanted = before.get("sent", 0) + len(asked)
    good = asked == [202] * 9 and waiting == 9 and settled(target, wanted)
    after = mails(target)
    report.add(PROOF, "keys: 9 mails that waited across the rotation arrive", good and "failed" not in after
               and after["arrived"] == before["arrived"] + 9, f"{waiting} waited, then {after}")  # fmt: skip

    asked = []
    command, environment = deploy.secrets_command(target, "--rotate", "keys")
    with subprocess.Popen(command, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as run:
        while run.poll() is None and len(asked) < 6:
            asked.append(customers[len(asked) % 3].ask_for_reset())
            time.sleep(4)
    good = settled(target, wanted + len(asked))
    after = mails(target)
    report.add(PROOF, "keys: mail sent while the keys change arrives", run.returncode == 0 and asked == [202] * len(asked)
               and good and "failed" not in after, f"{len(asked)} asked for, then {after}")  # fmt: skip
    report.add(PROOF, "keys: the shop works", *works(target, customer))
    report.add(PROOF, "keys: staff sign in with the second factor set up before", staff_sign_in(target, *staff) == 200)


def staff_sign_in(target: Target, password: str, secret: str, email: str = "admin@example.test") -> int:
    time.sleep(31 - time.time() % 30)  # a code works once, so wait for the next one
    browser = Browser(target)
    browser.refresh()
    status, _, _ = browser.call("POST", "/api/v1/auth/sign-in", {"email": email, "password": password})
    browser.refresh()
    return browser.call("POST", "/api/v1/auth/mfa/verify", {"code": totp(secret)})[0] if status == 200 else status


def prove(target: Target, report: Report, staff: tuple[str, str]) -> Customer:
    customer = Customer(target, report)
    report.add(PROOF, "a customer can sign in before", customer.sign_in() == 200)
    prove_password(target, report, "postgres", POSTGRES, customer)
    prove_password(target, report, "redis", REDIS, customer)
    prove_keys(target, report, customer, staff)
    return customer
