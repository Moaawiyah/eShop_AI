"""What a healthy system reports. The files in monitoring/prometheus/tests/ name only what a case is about; everything here is
added to each of their cases, because numbers that are missing are a problem of their own (MetricsSourceFailing)."""

from __future__ import annotations

import re

KUBE = 'job="kube-state-metrics", namespace="eshop"'
SERIES = [
    *[(f'up{{job="{job}", instance="{job}"}}', "1x200") for job in ("api", "worker", "watchdog", "kube-state-metrics", "alertmanager", "prometheus")],
    ('eshop_watchdog_last_round_timestamp_seconds{job="watchdog"}', "0+15x200"),
    *[(f'eshop_sample_ok{{job="{job}", source="{source}"}}', "1x200")
      for job, source in (("watchdog", "database"), ("watchdog", "budgets"), ("api", "dependencies"))],
    ('eshop_http_requests_total{job="api", method="GET", route="/health/live", status_class="2xx"}', "0+1x200"),
    ('eshop_db_pool_limit{job="api"}', "10x200"), ('eshop_db_pool_limit{job="worker"}', "10x200"),
    ('eshop_llm_requests_total{job="api", provider="mock", outcome="ok"}', "0x200"),
    ('eshop_jobs_finished_total{job="worker", job_type="import_products", outcome="failed"}', "0x200"),
    ('eshop_imports_total{job="worker", outcome="failed"}', "0x200"),
    (f'kube_pod_container_status_restarts_total{{{KUBE}, pod="backend-1", container="backend"}}', "0x200"),
    *[(f'{name}{{{KUBE}, deployment="{deployment}"}}', "1x200")
      for deployment in ("backend", "frontend", "worker", "watchdog", "redis", "mailpit")
      for name in ("kube_deployment_spec_replicas", "kube_deployment_status_replicas_available")],
    *[(f'{name}{{{KUBE}, statefulset="postgres"}}', "1x200") for name in ("kube_statefulset_replicas", "kube_statefulset_status_replicas_ready")],
]  # fmt: skip
TELLS_APART = re.compile(r'\b(?:job|source|deployment|statefulset)="[^"]*"')
INPUT = "    input_series:\n"


def complete(text: str) -> str:
    """One test file with these series in every case that has input and does not bring the series itself."""
    head, *cases = text.split(INPUT)
    for number, case in enumerate(cases):
        own = [line for line in case.splitlines() if line.startswith("      - {series: '")]
        missing = [(series, values) for series, values in SERIES
                   if not any(f"'{series.split('{')[0]}{{" in line and all(label in line for label in TELLS_APART.findall(series)) for line in own)]  # fmt: skip
        cases[number] = "".join(f"      - {{series: '{series}', values: '{values}'}}\n" for series, values in missing) + case
    return INPUT.join([head, *cases])


def about(texts: list[str], alert: str) -> str:
    """One file with every case that expects this alert somewhere. `*firing` is written out, because its anchor may be elsewhere."""
    head = "rule_files: [../alerts.yml]\nevaluation_interval: 15s\ntests:\n"
    found = []
    for text in texts:
        firing = re.findall(r"&firing ('.*')", text)
        plain = text.replace("&firing ", "").replace("*firing", firing[0] if firing else "")
        found += [case for case in re.split(r"^(?=  - name: )", plain, flags=re.M)[1:] if f'alertname="{alert}"' in case]
    return complete(head + "".join(found))
