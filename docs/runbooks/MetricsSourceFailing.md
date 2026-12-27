# MetricsSourceFailing

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A process runs, but it cannot read one of its sources (`database`, `budgets`, `dependencies`). The metrics of that source are absent, not zero.

## Trigger and end

For 2 minutes. Ends when the source can be read again.

## Impact

Alerts that need these numbers cannot fire.

## What to do

1. Is [DependencyDown](DependencyDown.md) firing too? Solve that first.
2. `dependencies`: `kubectl -n eshop logs deployment/backend --since=15m | grep "Metrics source"`. `database`, `budgets`: Search the Watchdog log: `kubectl -n eshop logs deployment/watchdog --since=1h | grep "Watchdog state changed"`.
3. Only one source fails while the database works: a missing right after a migration.
