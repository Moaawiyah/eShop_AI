# MonitoringPipelineFailing

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

Prometheus cannot evaluate rules or hand alerts over, or Alertmanager cannot send mail.

## Trigger and end

Any failure within 5 minutes, for 1 minute. Ends 5 minutes after the last one.

## Impact

Problems of the shop may stay unnoticed. This mail itself may not arrive: look with `scripts/cluster.sh monitoring status`.

## What to do

1. `kubectl -n eshop get pods -l app.kubernetes.io/component=mailpit`: Mailpit receives the mails.
2. `kubectl -n monitoring logs deployment/alertmanager --tail=50`, then `deployment/prometheus`.
3. `scripts/cluster.sh monitoring up` repairs changed or missing objects.
