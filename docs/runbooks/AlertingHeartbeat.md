# AlertingHeartbeat

Severity: none. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

This alert always fires. It shows that rules, Alertmanager and mail work.

## Trigger and end

Fires from the first minute and is repeated by mail every 12 hours. It never ends while alerting works.

## Impact

None while it fires. When it is missing, alerting is broken and nobody would be told.

## What to do

1. Nothing, while it is there.
2. Missing in Mailpit for more than 12 hours, or `scripts/cluster.sh monitoring status` fails: look at the pods in the namespace `monitoring`, then at [MonitoringPipelineFailing](MonitoringPipelineFailing.md).
