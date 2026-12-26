"""Safeguards of the application that must also hold in the cluster: schema, body limit, audit log."""

from __future__ import annotations

from functools import partial

from .core import NAMESPACE, REPO, Report, Target, wait_until
from .platform import query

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
EVENTS = ("auth.sign_in_failed", "auth.sign_in_locked", "access.denied")


def prove_schema(target: Target, report: Report) -> None:
    newest = max(path.name.split("_")[0] for path in VERSIONS.glob("[0-9]*.py"))
    found = query(target, "select version_num from alembic_version")
    report.add("migration", "the Job brought the database to the newest migration", found == newest, found)


def prove_body_limit(target: Target, report: Report) -> None:
    places = (("client-a", f"frontend.{NAMESPACE}.svc.cluster.local", 3000), ("deployment/backend", "127.0.0.1", 8000))
    for pod, host, port in places:
        run = target.python(pod, TOO_LARGE, host, str(port), target.origin)
        name = "frontend" if port == 3000 else "backend"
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
