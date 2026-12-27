# WatchdogFinding

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The Watchdog reports the queue, the jobs or the Gatekeeper as degraded or failed.

## Trigger and end

For 2 minutes, after three rounds of the Watchdog that agree. Ends when it reports `ok` or `unknown`.

## Impact

`queue`, `jobs`: work is late. `gatekeeper`: a budget is nearly used up; after that the assistant answers with keyword search.

## What to do

1. Dashboard "Watchdog and incidents": which component, since when?
2. `kubectl -n eshop logs deployment/watchdog --since=15m`: the reason.
3. `queue`: is the worker busy with a long import? `gatekeeper`: dashboard "Assistant and Gatekeeper".
