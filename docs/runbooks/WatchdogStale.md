# WatchdogStale

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The Watchdog does not run, or it has not completed a round for 2 minutes. It is the only source of the numbers about workers, queue, dead letters, schedules, database connections and budgets.

## Trigger and end

2 minutes after it disappeared, or 4 minutes after its last round. Ends 6 minutes after the next round. Alerts that need its numbers keep their state meanwhile.

## Impact

The shop works. A hanging worker, dead letters, late schedules and used-up budgets are not noticed.

## What to do

1. `kubectl -n eshop get pods -l app.kubernetes.io/component=watchdog`: is it there and ready? `Watchdog not started` in its log names a missing or wrong setting (exit code 2).
2. `kubectl -n eshop logs deployment/watchdog --tail=50`.
3. `kubectl -n eshop rollout restart deployment/watchdog`. It keeps no data.
