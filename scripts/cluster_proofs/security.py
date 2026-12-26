"""Security with APP_ENV=development: what stays enforced, what differs, who holds which secret."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.cookiejar
import json
import secrets
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from .core import NAMESPACE, REPO, Report, Target
from .platform import USERS, shell

HOLDERS = {
    "postgres": {"postgres-bootstrap"}, "redis": {"redis-auth"}, "worker": {"worker-secrets"},
    "backend": {"backend-secrets"}, "frontend": set(),
}  # fmt: skip
# Sign-in attempts from inside a pod through the frontend; every request carries another forged address.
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
sys.argv = ["manage", "create-admin", "--email", "admin@example.test", "--display-name", "Proof Admin"]
runpy.run_module("app.manage", run_name="__main__")
"""


class Browser:
    """A cookie-keeping client on the host, entering through the published port like a browser."""

    def __init__(self, target: Target) -> None:
        self.origin = target.origin
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, Any, dict[str, str]]:
        data = None if body is None else json.dumps(body).encode()
        sent = {"Origin": self.origin, "X-CSRF-Token": self.csrf, "Content-Type": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers=sent)
        try:
            response = self.opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        raw = response.read()
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw.decode(errors="replace")
        return response.status, parsed, {k.lower(): v for k, v in response.headers.items()}

    def refresh(self) -> dict[str, str]:
        _, payload, headers = self.call("GET", "/api/v1/auth/csrf")
        self.csrf = payload["csrf_token"]
        return headers


def totp(secret: str) -> str:
    """RFC 6238: the code an authenticator app would show."""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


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


def prove_rate_limits(target: Target, report: Report) -> None:
    proof = "trusted proxy and rate limits"
    base = f"http://frontend.{NAMESPACE}.svc.cluster.local:3000"
    seen = {}
    for client, count in (("client-a", 7), ("client-b", 1)):
        run = target.python(client, ATTEMPTS, base, target.origin, str(count))
        seen[client] = json.loads(run.stdout) if run.returncode == 0 else [run.stderr[-200:]]
    first = seen["client-a"]
    report.add(proof, "the sixth failed sign-in is blocked although each one forges another address",
               first[:5] == [401] * 5 and first[5:] == [429, 429], str(first))  # fmt: skip
    report.add(proof, "a second client keeps its own limit", seen["client-b"] == [401], str(seen["client-b"]))


def prove_mfa(target: Target, report: Report) -> None:
    proof = "staff mfa"
    password = f"proof {secrets.token_hex(16)} pass"
    created = target.kubectl("-n", NAMESPACE, "exec", "-i", "deployment/backend", "--", "python", "-c", ADMIN,
                             stdin=password + "\n", check=False)  # fmt: skip
    browser = Browser(target)
    browser.refresh()
    status, _, _ = browser.call("POST", "/api/v1/auth/sign-in", {"email": "admin@example.test", "password": password})
    report.add(proof, "an administrator can sign in", created.returncode == 0 and status == 200, f"HTTP {status}")
    browser.refresh()
    status, problem, _ = browser.call("GET", "/api/v1/admin/users")
    code = problem.get("code") if isinstance(problem, dict) else ""
    report.add(proof, "without a second factor the back office stays closed",
               status == 403 and code == "mfa_enrollment_required", f"HTTP {status} {code}")  # fmt: skip
    status, enrolled, _ = browser.call("POST", "/api/v1/auth/mfa/enroll", {"password": password})
    if report.add(proof, "enrollment returns a secret", status == 200, f"HTTP {status}"):
        status, _, _ = browser.call("POST", "/api/v1/auth/mfa/confirm", {"code": totp(enrolled["secret"])})
        opened, _, _ = browser.call("GET", "/api/v1/admin/users")
        report.add(proof, "after confirming a code it opens", (status, opened) == (200, 200), f"HTTP {status}, {opened}")


def prove_secrets(target: Target, report: Report, values: dict[str, dict[str, str]]) -> None:
    proof = "secret isolation"
    private = {value for data in values.values() for value in data.values() if len(value) >= 32}
    for component in USERS:
        allowed = {value for name in HOLDERS[component] for value in values[name].values()}
        env = shell(target, component, "env").stdout
        foreign = [value for value in private - allowed if value in env]
        own = all(value in env for value in allowed)  # proves that the environment was really read
        token = shell(target, component, "test -e /var/run/secrets/kubernetes.io && echo yes").stdout.strip()
        report.add(proof, f"{component} holds only its own secrets and no Kubernetes token",
                   bool(env) and own and not foreign and token == "")  # fmt: skip
    pods = [pod["metadata"]["name"] for pod in target.get("pods")["items"]]  # also the migration and the probes
    logs = "".join([*report.logs, *(target.kubectl("-n", NAMESPACE, "logs", pod).stdout for pod in pods)])
    objects = target.kubectl("-n", NAMESPACE, "get", "all,configmaps,events", "-o", "json").stdout
    leaked = sum(value in logs + objects for value in private)
    report.add(proof, "no secret value in logs, pod definitions, ConfigMaps or events", leaked == 0 and bool(logs),
               f"{leaked} found in {len(logs) // 1024} KiB of logs from {len(pods) + len(report.logs)} pods")  # fmt: skip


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


INDEPENDENT = (prove_smoke, prove_sessions, prove_rate_limits, prove_mfa, prove_environment)
