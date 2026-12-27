# WorkerStale

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The label `state` says which case it is. `hung`: a worker that nobody stopped has given no sign of life for 90 seconds, or it gives one but the waiting jobs do not move. `never_started`: this database has never seen a worker. A worker that was stopped is neither: that is [TargetDown](TargetDown.md) for `worker`.

## Trigger and end

`hung`: after 1 more minute; ends when the worker works again or a new one has replaced it. One hanging worker beside a healthy one is noticed. `never_started`: after 10 minutes; ends with the first sign of life. Both numbers come from the Watchdog; while they are missing, the alert keeps its state.

## Impact

Mail, imports, price updates and clean-up wait in the queue. Nothing is lost.

## What to do

1. `kubectl -n eshop get pods -l app.kubernetes.io/component=worker` and its log.
2. Search the Watchdog log: `kubectl -n eshop logs deployment/watchdog --since=1h | grep "Watchdog state changed"`. `no_beat`: it is silent. `queue_does_not_move`: it shows life but does not work. `never_started`: no worker yet.
3. A stuck worker is restarted by its liveness check after about 2 minutes. Does the alert end then?
4. `never_started`: does the pod start at all, and do worker and Watchdog have the same `POSTGRES_HOST` and `POSTGRES_DB`?
