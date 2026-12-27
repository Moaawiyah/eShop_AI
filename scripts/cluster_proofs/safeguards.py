"""Safeguards of the application that must also hold in the cluster: schema, body limit, audit log."""

from __future__ import annotations

import json
from functools import partial

from .core import REPO, Report, Target, pins, wait_until
from .platform import query, shell
from .visitors import Visitors

VERSIONS = REPO / "backend" / "migrations" / "versions"
# Announces a body of 1 MiB and one byte but sends none, so the answer can only be about the size.
TOO_LARGE = """
import http.client, sys
host, port, origin = sys.argv[1:]
connection = http.client.HTTPConnection(host, int(port), timeout=20)
connection.putrequest("POST", "/api/v1/auth/sign-in")
for name, value in {"Origin": origin, "Content-Type": "application/json", "Content-Length": 1024 * 1024 + 1}.items():
    connection.putheader(name, str(value))
connection.endheaders()
print(connection.getresponse().status)
"""
REDIS = """
import json, os, redis
seen = {}
def attempt(name, action):
    try:
        action(); seen[name] = "ok"
    except redis.RedisError as error:
        seen[name] = type(error).__name__
mine = redis.Redis(host="redis", username="eshop_app", password=os.environ["REDIS_PASSWORD"])
attempt("own key", lambda: mine.set("eshop:proof", "1", ex=5))
attempt("other key", lambda: mine.set("proof", "1", ex=5))
for command in (["FLUSHALL"], ["CONFIG", "GET", "*"], ["KEYS", "*"], ["ACL", "LIST"]):
    attempt(command[0], lambda: mine.execute_command(*command))
attempt("without password", lambda: redis.Redis(host="redis").ping())
print(json.dumps(seen))
"""
EVENTS = ("auth.sign_in_failed", "auth.sign_in_locked", "access.denied")


def prove_schema(target: Target, report: Report) -> None:
    newest = max(path.name.split("_")[0] for path in VERSIONS.glob("[0-9]*.py"))
    found = query(target, "select version_num from alembic_version")
    report.add("migration", "the Job brought the database to the newest migration", found == newest, found)


def prove_redis(target: Target, report: Report) -> None:
    """The access list of start-redis.sh, with the application's own password."""
    seen = json.loads(target.python("deployment/backend", REDIS).stdout or "{}")
    pinned = pins()["REDIS_IMAGE"].split(":")[1].split("-")[0]
    version = shell(target, "redis", "redis-server --version").stdout
    report.add("redis", "the pinned version runs", f"v={pinned} " in version, version.strip()[:40])
    wanted = {"own key": "ok", "other key": "NoPermissionError", "FLUSHALL": "NoPermissionError", "CONFIG": "NoPermissionError",
              "KEYS": "NoPermissionError", "ACL": "NoPermissionError", "without password": "AuthenticationError"}  # fmt: skip
    report.add("redis", "the application may use only its own keys and no dangerous command", seen == wanted, str(seen))


def prove_body_limit(target: Target, report: Report, visitors: Visitors) -> None:
    answers = {"frontend": visitors.python(0, TOO_LARGE, visitors.node, "30080", target.origin),
               "backend": target.python("deployment/backend", TOO_LARGE, "127.0.0.1", "8000", target.origin)}  # fmt: skip
    for name, run in answers.items():
        report.add("request size", f"the {name} refuses a body over 1 MiB", run.stdout.strip() == "413",
                   run.stdout.strip() or run.stderr[-200:])  # fmt: skip


def _recorded(target: Target, sql: str) -> bool:
    return query(target, sql) not in ("", "0")


def prove_audit(target: Target, report: Report) -> None:
    """After the sign-in and back-office proofs, whose refusals must be in the audit log."""
    for action in EVENTS:
        sql = f"select count(*) from audit_events where action = '{action}'"  # fixed names above
        written = wait_until(partial(_recorded, target, sql), 15)  # queued, then written
        report.add("audit log", f"{action} is recorded", written, f"{query(target, sql)} entries")
    rights = query(target, "select string_agg(p, ',') from unnest(array['UPDATE','DELETE','TRUNCATE']) p "
                           "where has_table_privilege(current_user, 'audit_events', p)")  # fmt: skip
    report.add("audit log", "the application role may not change or empty it", rights == "None", f"rights: {rights}")
