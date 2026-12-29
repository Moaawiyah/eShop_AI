# ScheduleOverdue

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A planned run of a schedule is missing although a worker is alive. Without a worker only [WorkerStale](WorkerStale.md) fires.

## Trigger and end

For 5 minutes. Ends with the next run.

## Impact

Old sessions, carts or files stay longer.

## What to do

1. `kubectl -n eshop logs deployment/worker --since=1h | grep -i schedul`.
2. Do all processes have the same `SCHEDULE_*` values? The chart gives them the same; a manual change does not.
