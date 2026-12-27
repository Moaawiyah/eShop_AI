# WorkerStale

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

No worker has written a sign of life to the database for 90 seconds, or none came within 10 minutes after the installation.

## Trigger and end

Fires after 1 more minute, ends with the next sign of life. While the database numbers are missing it keeps its state. The number is the age of the newest sign of life: with several workers one healthy worker hides a stuck one. The chart runs one.

## Impact

Mail, imports, price updates and clean-up wait in the queue. Nothing is lost.

## What to do

1. `kubectl -n eshop get pods -l app.kubernetes.io/component=worker` and its log.
2. A stuck worker is restarted by its liveness check after about 2 minutes. Does the alert end then?
3. After a failed update the worker stays down until the next good one: roll back, [GITOPS](../GITOPS.md).
