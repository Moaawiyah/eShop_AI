# MetricsSourceFailing

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A program answers, but some of its numbers are missing. The label `source` says which: it cannot read a source, or it does not report the numbers at all.

## Trigger and end

For 2 minutes. Ends when the numbers are back. When the program itself does not answer, that is [TargetDown](TargetDown.md) or [WatchdogStale](WatchdogStale.md). All sources share their mails, and in a rare case one comes twice ([MONITORING](../MONITORING.md)).

## Impact

Alerts that need these numbers cannot fire.

## What to do

1. Is [DependencyDown](DependencyDown.md) firing too? Solve that first.
2. `dependencies`: `kubectl -n eshop logs deployment/backend --since=15m | grep "Metrics source"`. `database`, `budgets`: Search the Watchdog log: `kubectl -n eshop logs deployment/watchdog --since=1h | grep "Watchdog state changed"`.
3. Only `database` fails while PostgreSQL works: a missing right after a migration.
4. `kubernetes_pods`, `kubernetes_deployments`, `kubernetes_statefulsets`: kube-state-metrics answers but may not read them, so [PodRestarting](PodRestarting.md) and [WorkloadUnavailable](WorkloadUnavailable.md) cannot fire. `kubectl -n monitoring logs deployment/kube-state-metrics --tail=50` says `forbidden` (a right is missing) or `i/o timeout` (its network rule still has the old address of the Kubernetes API, for example after a restart of Docker). `scripts/cluster.sh monitoring up` restores the rights and fills in the present address.
5. `requests`, `pool`, `assistant` (API), `worker_pool`, `jobs`, `imports` (worker): the program does not report a metric that it always has: a mistake in its last version. Roll back, [GITOPS](../GITOPS.md).
