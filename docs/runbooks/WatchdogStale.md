# WatchdogStale

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The Watchdog answers Prometheus, but it has not completed a round for 2 minutes.

## Trigger and end

For 2 more minutes. Ends with the next round. A Watchdog that does not answer at all is [TargetDown](TargetDown.md).

## Impact

Problems with the queue, schedules and budgets are not noticed.

## What to do

1. `kubectl -n eshop logs deployment/watchdog --tail=50`.
2. `kubectl -n eshop rollout restart deployment/watchdog`. It keeps no data.
