"""Live proof that Prometheus reads all three processes of the real shop and that their numbers are right (conditions 6, 7 and 10
of the owner, docs/SECURITY.md 16.1). Visits, two questions to the assistant and two clean-up jobs that the shop runs anyway make
the traffic; no account and no order is created. PostgreSQL is the second opinion."""

from __future__ import annotations

import base64
import re
import time

from chart_checks import services
from cluster_proofs.browser import Browser
from cluster_proofs.core import Report, Target, wait_until

from . import contract, manifests, stack
from .metrics_access import answer
from .metrics_strangers import SHOP

PROOF = "metrics Services: numbers"
GROUPS = {"api": ("backend-metrics", "API_METRICS"), "worker": ("worker-metrics", "WORKER_METRICS"), "watchdog": ("watchdog-metrics", "WATCHDOG_METRICS")}
VISITS, MARK, JOB = 20, "quokka", "cleanup.sessions"
# After the traffic these are above 0. All others of the contract have to be there, but 0 is a healthy value for them.
ABOVE_ZERO = {
    "api": ("eshop_http_requests_total", "eshop_http_request_duration_seconds_count", "eshop_db_pool_limit", "eshop_dependency_up", "eshop_sample_ok",
            "eshop_assistant_turns_total", "eshop_assistant_turn_duration_seconds_count", "eshop_llm_requests_total", "eshop_llm_tokens_total",
            "eshop_llm_request_duration_seconds_count", "eshop_assistant_tool_calls_total", "eshop_gatekeeper_checks_total"),
    "worker": ("eshop_jobs_finished_total", "eshop_job_duration_seconds_count", "eshop_db_pool_limit"),
    "watchdog": ("eshop_watchdog_state", "eshop_watchdog_answer_seconds", "eshop_watchdog_last_round_timestamp_seconds", "eshop_sample_ok",
                 "eshop_db_server_connections", "eshop_db_server_connections_limit", "eshop_workers_alive", "eshop_gatekeeper_budget_used",
                 "eshop_gatekeeper_budget_limit"),
}  # fmt: skip
MAY_BE_ABSENT = {"eshop_schedule_overdue"}  # until the first slot of a schedule is due
VISITED = 'sum(eshop_http_requests_total{method="GET", route="/api/v1/products"})'
SERIES = 'count(eshop_http_requests_total{route=~"/api/v1/products.*|unmatched"})'
FINISHED = f'sum(eshop_jobs_finished_total{{job_type="{JOB}", outcome="succeeded"}})'
FINISHED_SQL = f"SELECT count(*) FROM jobs WHERE job_type = '{JOB}' AND status = 'succeeded'"
STARTED = 'max(process_start_time_seconds{job="api"})'
# Name, expression, the same in SQL, accepted difference. The connections move all the time.
AGREE = (
    ("most connections", "max(eshop_db_server_connections_limit)", "SELECT setting FROM pg_settings WHERE name = 'max_connections'", 0),
    ("connections now", "max(eshop_db_server_connections)", "SELECT count(*) - 1 FROM pg_stat_activity WHERE backend_type = 'client backend'", 3),
    ("dead letters", "max(eshop_jobs_dead_letters)", "SELECT count(*) FROM jobs WHERE status = 'failed' AND discarded_at IS NULL", 0),
    ("living workers", "max(eshop_workers_alive)",
     "SELECT count(*) FROM worker_heartbeats WHERE state <> 'stopped' AND last_beat_at > now() - interval '90 seconds'", 0),
    ("orders since the API started", 'sum(eshop_checkouts_total{outcome=~"paid|payment_failed"})',
     "SELECT count(*) FROM orders WHERE created_at > to_timestamp({started})", 0),
)  # fmt: skip


def sql(target: Target, statement: str) -> int:
    """As the superuser, inside the pod of PostgreSQL. Returns the one number that the statement asks for (0: none)."""
    text = target.kubectl("-n", SHOP, "exec", "statefulset/postgres", "--", "psql", "-U", "postgres", "-d", "eshop", "--no-psqlrc",
                          "-v", "ON_ERROR_STOP=1", "-qAtc", statement).stdout.strip()  # fmt: skip
    return int(text or 0)


def number(target: Target, expression: str) -> float:
    found = stack.query(target, expression)
    return float(found[0]["value"][1]) if found else 0.0


def traffic(target: Target) -> set[int]:
    """The answers to the visits. Markers in the search, the address and the question; also paths and methods that do not exist."""
    visitor = Browser(target)
    codes = {visitor.call("GET", f"/api/v1/products?page_size=1&q={MARK}%40example.com")[0] for _ in range(VISITS)}
    for n in range(VISITS):
        visitor.call("GET", f"/api/v1/{MARK}/{n}?token={MARK}{n}")
        visitor.call("PUT", f"/api/v1/products/{MARK}-{n}")
    visitor.refresh()
    question = {"message": f"I am {MARK}@example.com, show me headphones"}
    codes.add(visitor.call("POST", "/api/v1/assistant/messages", question)[0])
    sql(target, f"INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at) VALUES ('{JOB}', '{{}}', 'queued', 0, 3, now())")
    return codes


def prove_traffic(target: Target, report: Report) -> None:
    """Twice the same: the first time may create series, the second time only counts."""
    start = number(target, VISITED), number(target, FINISHED), sql(target, FINISHED_SQL)
    series, codes, seen = [], set(), [0.0, 0.0, 0.0]
    for turn in (1, 2):
        codes |= traffic(target)

        def counted(turn: int = turn) -> bool:
            now = number(target, VISITED), number(target, FINISHED), sql(target, FINISHED_SQL)
            seen[:] = [after - before for after, before in zip(now, start, strict=True)]
            return seen[0] >= turn * VISITS and seen[1] == seen[2] >= turn

        wait_until(counted, 90, 5)
        time.sleep(16)  # one more reading, for one visit too many
        series.append(number(target, SERIES))
    counted(2)
    report.add(PROOF, "the visits and the questions were answered", codes == {200}, str(sorted(codes)))
    report.add(PROOF, f"{2 * VISITS} visits are counted, no more and no less", seen[0] == 2 * VISITS, f"{seen[0]:.0f}")
    report.add(PROOF, "finished jobs: as many as in PostgreSQL", seen[1] == seen[2] >= 2, f"{seen[1]:.0f} and {seen[2]:.0f}")
    report.add(PROOF, "more unknown paths and methods add no series", series[0] == series[1] > 0, f"{series}")


def prove_contract(target: Target, report: Report) -> None:
    for job, names in ABOVE_ZERO.items():
        zero = [name for name in names if not number(target, f'sum({name}{{job="{job}"}})') > 0]
        report.add(PROOF, f"{job}: {len(names)} named metrics are above 0", not zero, ", ".join(zero))
        metrics = [m.name + ("_count" if m.kind == "histogram" else "") for m in getattr(contract.catalog(), GROUPS[job][1])]
        absent = [name for name in metrics if name not in MAY_BE_ABSENT and not stack.query(target, f'count({name}{{job="{job}"}})')]
        report.add(PROOF, f"{job}: all {len(metrics)} metrics of the contract are there", not absent, ", ".join(absent))


def prove_against_sql(target: Target, report: Report) -> None:
    """Numbers that move are asked again until both agree at the same moment."""
    for name, expression, statement, tolerance in AGREE:
        pair: list[float] = []

        def agree(expression: str = expression, statement: str = statement, tolerance: int = tolerance, pair: list[float] = pair) -> bool:
            pair[:] = [number(target, expression), sql(target, statement.replace("{started}", str(number(target, STARTED))))]
            return bool(stack.query(target, expression)) and abs(pair[0] - pair[1]) <= tolerance

        report.add(PROOF, f"{name}: Prometheus and PostgreSQL agree", wait_until(agree, 60, 5), f"{pair[0]:.0f} and {pair[1]:.0f}")


def secrets(target: Target) -> list[str]:
    """Only searched for, never shown."""
    items = target.get("secrets", namespace=SHOP)["items"]
    values = [base64.b64decode(value).decode(errors="replace").strip() for item in items for value in (item.get("data") or {}).values()]
    return [value for value in values if len(value) >= 12]


def unusual(text: str) -> list[str]:
    """Label values that look like an address, a question or an ID instead of a fixed word or a route template."""
    values = set(re.findall(r'="((?:[^"\\]|\\.)*)"', text))
    return [value for value in values if not re.fullmatch(r"[\w./{}+ -]{1,80}", value) or re.search(r"\d{5}|[0-9a-f]{16}", value)]


def private(text: str, known: list[str]) -> dict[str, int]:
    """How much there is of what must never be in an answer. Counts only: a finding is not shown."""
    return {"marker": text.lower().count(MARK), "Secret": sum(text.count(value) for value in known), "address or ID": len(unusual(text))}


def prove_content(target: Target, report: Report) -> None:
    known = secrets(target)
    report.add(PROOF, "the Secrets of the shop are known, so that they can be searched for", len(known) > 0, f"{len(known)}")
    settings = (manifests.FOLDER / "prometheus" / "prometheus.yml").read_text(encoding="utf-8")
    for job, (name, _) in GROUPS.items():
        text = answer(target, name, services.APPROVED[name].port)
        read = "\neshop_" in text
        report.add(PROOF, f"{job}: its answer could be read", read, f"{len(text)} characters")
        found = private(text, known)
        for what, number_found in found.items():
            report.add(PROOF, f"{job}: no {what} in its answer", read and number_found == 0, str(number_found) if read else "not read, so not checked")
        # The same search in the same answer with something private in it: it must be found, each kind by itself.
        for what, planted in {"marker": MARK, "Secret": (known or [""])[0], "address or ID": "somebody@example.com"}.items():
            more = private(f'{text}\neshop_planted{{value="{planted}"}} 1\n', known)
            report.add(PROOF, f"{job}: control: a planted {what} is found", bool(planted) and more[what] > found[what])
        limit = int(re.findall(rf"job_name: {job}\n +sample_limit: (\d+)", settings)[0])
        samples = number(target, f'scrape_samples_scraped{{job="{job}"}}')
        report.add(PROOF, f"{job}: fewer than half of the samples that Prometheus accepts", 0 < samples < limit / 2, f"{samples:.0f} of {limit}")


def prove(target: Target, report: Report) -> None:
    for job, (name, _) in GROUPS.items():
        found = {r["metric"]["instance"]: r["value"][1] for r in stack.query(target, f'up{{job="{job}"}}')}
        good = list(found) == [f"{name}.{SHOP}.svc.cluster.local:{services.APPROVED[name].port}"] and list(found.values()) == ["1"]
        report.add(PROOF, f"up is 1 for {name}", good, str(found))
    prove_traffic(target, report)
    prove_contract(target, report)
    prove_against_sql(target, report)
    prove_content(target, report)
