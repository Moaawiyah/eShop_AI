"""Security with APP_ENV=development: what stays enforced, what differs, who holds which secret."""

from __future__ import annotations

import json
import secrets
import subprocess
import sys

from .browser import Browser, totp
from .core import NAMESPACE, REPO, Report, Target
from .deploy import releases, secret_values
from .platform import USERS, shell
from .visitors import Visitors

# Sign-in attempts of one visitor; every request carries another forged address.
ATTEMPTS = """
import http.cookiejar, json, sys, urllib.error, urllib.request
base, origin, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
token = json.load(opener.open(base + "/api/v1/auth/csrf", timeout=20))["csrf_token"]
seen = []
for i in range(count):
    body = json.dumps({"email": f"nobody{i}@example.test", "password": "wrong password 123"}).encode()
    request = urllib.request.Request(base + "/api/v1/auth/sign-in", data=body, headers={
        "Content-Type": "application/json", "Origin": origin, "X-CSRF-Token": token,
        "X-Forwarded-For": f"203.0.113.{i + 1}"})
    try:
        seen.append(opener.open(request, timeout=20).status)
    except urllib.error.HTTPError as error:
        seen.append(error.code)
print(json.dumps(seen))
"""
# Runs the real settings class in the backend pod. Prints only "accepted" or the setting that was refused.
STAGING = """
import json, os, re, sys
from app.core.settings import Settings
os.environ.update(json.loads(sys.argv[1]))
try:
    Settings(); print("accepted")
except ValueError as error:
    print(re.search(r"Value error, (\\S+)", str(error)).group(1))
"""
ADMIN = """
import os, runpy, sys
os.environ["ESHOP_ADMIN_PASSWORD"] = sys.stdin.readline().strip()
sys.argv = ["manage", "create-admin", "--email", sys.argv[1], "--display-name", "Proof Admin"]
runpy.run_module("app.manage", run_name="__main__")
"""


def prove_smoke(target: Target, report: Report) -> None:
    """The existing smoke test: register, sign in, cart, simulated checkout, assistant (mock provider)."""
    script = REPO / "scripts" / "smoke_stack.py"
    run = subprocess.run([sys.executable, str(script), "--base", target.origin], capture_output=True, text=True,
                         timeout=120, check=False)  # fmt: skip
    steps = [line for line in run.stdout.splitlines() if line.startswith("ok")]
    report.add("application", "the smoke test passes through the published port", run.returncode == 0,
               f"{len(steps)} steps" if run.returncode == 0 else run.stdout[-300:])  # fmt: skip


def prove_sessions(target: Target, report: Report) -> None:
    proof = "sessions and csrf"
    browser = Browser(target)
    cookie = browser.refresh().get("set-cookie", "").lower()
    report.add(proof, "session cookie is HttpOnly and SameSite", "httponly" in cookie and "samesite=" in cookie)
    body = {"email": "nobody@example.test", "password": "wrong password 123"}
    path = "/api/v1/auth/sign-in"
    status, _, _ = browser.call("POST", path, body, X_CSRF_Token="")
    report.add(proof, "a request without the CSRF token is refused", status == 403, f"HTTP {status}")
    status, _, _ = browser.call("POST", path, body, Origin="http://evil.example")
    report.add(proof, "a request from a foreign origin is refused", status == 403, f"HTTP {status}")
    status, _, _ = browser.call("GET", "/api/v1/admin/users")
    report.add(proof, "back-office API refuses a visitor", status in (401, 403), f"HTTP {status}")


def prove_rate_limits(target: Target, report: Report, visitors: Visitors) -> None:
    """Also shows that the real address of a visitor reaches the backend: with the address of the node or of
    the frontend instead, both visitors would share one limit."""
    proof = "trusted proxy and rate limits"
    seen = []
    for visitor, count in enumerate((7, 1)):
        run = visitors.python(visitor, ATTEMPTS, visitors.base, target.origin, str(count))
        seen.append(json.loads(run.stdout) if run.returncode == 0 else [run.stderr[-200:]])
    first, second = seen
    report.add(proof, "the sixth failed sign-in is blocked although each one forges another address",
               first[:5] == [401] * 5 and first[5:] == [429, 429], str(first))  # fmt: skip
    report.add(proof, "a second visitor keeps its own limit", second == [401], str(second))


def prove_mfa(target: Target, report: Report, email: str = "admin@example.test") -> tuple[str, str]:
    """Returns the password and the MFA secret, for proofs that sign in again."""
    proof = "staff mfa"
    password, secret = f"proof {secrets.token_hex(16)} pass", ""
    created = target.python("deployment/backend", ADMIN, email, stdin=password + "\n")
    browser = Browser(target)
    browser.refresh()
    status, _, _ = browser.call("POST", "/api/v1/auth/sign-in", {"email": email, "password": password})
    report.add(proof, "an administrator can sign in", created.returncode == 0 and status == 200, f"HTTP {status}")
    browser.refresh()
    status, problem, _ = browser.call("GET", "/api/v1/admin/users")
    code = problem.get("code") if isinstance(problem, dict) else ""
    report.add(proof, "without a second factor the back office stays closed",
               status == 403 and code == "mfa_enrollment_required", f"HTTP {status} {code}")  # fmt: skip
    status, enrolled, _ = browser.call("POST", "/api/v1/auth/mfa/enroll", {"password": password})
    if report.add(proof, "enrollment returns a secret", status == 200, f"HTTP {status}"):
        secret = enrolled["secret"]
        status, _, _ = browser.call("POST", "/api/v1/auth/mfa/confirm", {"code": totp(secret)})
        opened, _, _ = browser.call("GET", "/api/v1/admin/users")
        report.add(proof, "after confirming a code it opens", (status, opened) == (200, 200), f"HTTP {status}, {opened}")
    known = {password, secret, browser.csrf, *(cookie.value or "" for cookie in browser.jar)} - {""}
    # Counted here, because the passwords of customers join them later.
    report.add("secret isolation", "password, MFA secret and session tokens of an administrator are known here", len(known) >= 4)
    report.private |= known
    return password, secret


def prove_secrets(target: Target, report: Report) -> None:
    proof = "secret isolation"
    values = secret_values(target)
    private = {value for data in values.values() for value in data.values() if len(value) >= 32}
    for component in USERS:
        allowed = set(values.get(f"{component}-secrets", {}).values())
        env = shell(target, component, "env").stdout
        foreign = [value for value in private - allowed if value in env]
        # Proves that the environment was really read. By name: after a rotation PostgreSQL still shows the old values.
        own = all(f"{key}=" in env for key in values.get(f"{component}-secrets", {}))
        token = shell(target, component, "test -e /var/run/secrets/kubernetes.io && echo yes").stdout.strip()
        report.add(proof, f"{component} holds only its own secrets and no Kubernetes token",
                   bool(env) and own and not foreign and token == "")  # fmt: skip
    pods = [pod["metadata"]["name"] for pod in target.get("pods")["items"]]  # also the migration and the probes
    logs = "".join([*report.logs, *(target.kubectl("-n", NAMESPACE, "logs", pod).stdout for pod in pods)])
    objects = target.kubectl("-n", NAMESPACE, "get", "all,configmaps,events", "-o", "json").stdout
    searched = private | report.private
    leaked = sum(value in logs + objects for value in searched)
    report.add(proof, "no secret value in logs, pod definitions, ConfigMaps or events", leaked == 0 and bool(logs),
               f"{leaked} of {len(searched)} found in {len(logs) // 1024} KiB of logs from {len(pods) + len(report.logs)} pods")  # fmt: skip


    revisions = releases(target)
    data = "".join(revisions.values())
    readable = all(f'"name":"{chart}"' in data for chart in ("eshop-data", "eshop-app")) and "kind: Deployment" in data
    leaked = sum(value in data for value in searched)
    report.add(proof, "no secret value in the release data of Helm", leaked == 0 and readable,
               f"{leaked} of {len(searched)} found in {len(data) // 1024} KiB from {len(revisions)} revisions")  # fmt: skip


def prove_environment(target: Target, report: Report) -> None:
    """Staging refuses only the settings that plain HTTP needs; the rest of the table in DEVELOPMENT 7.4
    follows from these two settings and from APP_ENV, and is covered by the backend's own tests."""
    proof = "APP_ENV=development"
    https = {"ALLOWED_ORIGINS": "https://shop.example.test"}
    cookie = {"SESSION_COOKIE_SECURE": "true"}
    cases: list[tuple[str, dict[str, str], str]] = [
        ("staging refuses plain HTTP origins", cookie, "ALLOWED_ORIGINS"),
        ("staging refuses cookies without Secure", https, "SESSION_COOKIE_SECURE"),
        ("with HTTPS and Secure cookies staging accepts every other setting", https | cookie, "accepted"),
        ("staging still refuses optional staff MFA", https | cookie | {"ADMIN_MFA_REQUIRED": "false"},
         "ADMIN_MFA_REQUIRED"),
    ]  # fmt: skip
    for name, changes, expected in cases:
        run = target.python("deployment/backend", STAGING, json.dumps({"APP_ENV": "staging"} | changes))
        report.add(proof, name, run.stdout.strip() == expected, run.stdout.strip() or run.stderr[-200:])
    status, _, headers = Browser(target).call("GET", "/api/v1/docs")
    report.add(proof, "documented differences: API docs on, no HSTS header",
               status == 200 and "strict-transport-security" not in headers, f"HTTP {status}")  # fmt: skip


INDEPENDENT = (prove_smoke, prove_sessions, prove_mfa, prove_environment)  # and prove_rate_limits
