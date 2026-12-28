# TargetDown

Severity: critical for the API and the worker, warning for the rest. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

Prometheus gets no metrics from a process, or a process that must exist is not known any more.

## Trigger and end

Fires after 1 minute (API, worker) or 2 minutes (kube-state-metrics, Alertmanager, Prometheus, Argo CD when it is installed). For the API and the worker it ends 6 minutes after they answer again, so that their late effects stay silent. A missing Watchdog is [WatchdogStale](WatchdogStale.md).

## Impact

`api`: the shop is probably down. `worker`: mail, imports and clean-up wait; nothing is lost. The rest: the shop works, but alerts that need these numbers cannot fire.

## What to do

1. `kubectl -n eshop get pods` (or `-n monitoring`): is the pod there and ready?
2. `kubectl -n eshop logs deployment/backend --tail=50`, and with `--previous` after a restart.
3. The pod is healthy but the alert stays: the metrics port failed to start (log: `Metrics server not started`) or a network rule is missing: `scripts/cluster.sh monitoring status`.
4. `kube-state-metrics`: did the address of the cluster change, for example after a restart of Docker? Its network rule keeps the old one. `scripts/cluster.sh monitoring up` fills in the new one.
5. After a bad update: roll back, [GITOPS](../GITOPS.md).
