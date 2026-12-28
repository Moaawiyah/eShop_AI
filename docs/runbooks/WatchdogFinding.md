# WatchdogFinding

Severity: critical for the API, warning for the rest. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The Watchdog reports the API as failed, or the queue, the jobs or the Gatekeeper as degraded or failed.

## Trigger and end

For 2 minutes, after three rounds of the Watchdog that agree. Ends when it reports `ok`, for the API also `degraded`. `unknown`, or no report, is no end.

## Impact

`api`: the shop is probably down, although the API may still send metrics. `queue`, `jobs`: work is late. `gatekeeper`: a budget is nearly used up; after that the assistant answers with keyword search.

## What to do

1. Dashboard "Watchdog and incidents": which component, since when?
2. Search the Watchdog log: `kubectl -n eshop logs deployment/watchdog --since=1h | grep "Watchdog state changed"`. It has the component, the state and the reason.
3. `api`: `not_ready` means that the API answers, but cannot reach PostgreSQL. `PublicPortSilentError`: its public port gives no answer, so it hangs: look at its log; its liveness check restarts it. Any other reason: its metrics port gives no answer.
4. `queue`: is the worker busy with a long import? `gatekeeper`: dashboard "Assistant and Gatekeeper".
