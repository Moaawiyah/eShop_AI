# HighErrorRate

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

More than 1% of the API requests are answered with 5xx (NFR-PERF-004). Health probes are left out.

## Trigger and end

At least 5 errors within 5 minutes and a share above 1%, for 2 minutes. Ends when the errors are older than 5 minutes.

## Impact

Customers see errors.

## What to do

1. Dashboard "API latency and errors", panel "Failed requests by route".
2. Search the API log for errors: `kubectl -n eshop logs deployment/backend --since=10m | grep ERROR`. The correlation ID of a line is in all lines of the same request.
3. Did customers miss a part of a page? `kubectl -n eshop logs deployment/frontend --since=10m | grep "backend read failed"` names the route: such a page may still answer 200, so it can happen without this alert. A few such lines during an update or a restart of the API are known.
4. Did it begin with an update? Roll back, [GITOPS](../GITOPS.md).
