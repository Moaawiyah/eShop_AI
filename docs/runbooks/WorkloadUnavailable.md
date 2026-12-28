# WorkloadUnavailable

Severity: critical, warning for Mailpit and the Watchdog. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

Fewer pods of a part of the shop are ready than wanted, or none. A part that somebody set to 0 pods, and a deleted storefront, count too.

## Trigger and end

For 3 minutes, longer than a normal update takes. Ends 5 minutes after enough pods are ready. While kube-state-metrics gives no numbers it keeps its state.

## Impact

`frontend`, `backend`, `postgres`: the shop is down when no pod is left. `redis`: nobody can sign in. `worker`: mail and imports wait. `mailpit`: no mail arrives, also none about this. `watchdog`: hanging workers and dead letters are not noticed.

## What to do

1. `kubectl -n eshop get deployments,statefulsets,pods`: which pods are missing?
2. `kubectl -n eshop describe pod <pod>`: the reason is at the end, under Events. For reasons such as `ImagePullBackOff` see [PodRestarting](PodRestarting.md); this alert silences that one.
3. The pod runs but is not ready: `kubectl -n eshop logs <pod> --tail=50`.
4. No pod at all: `kubectl -n eshop get events`. Somebody set it to 0: `kubectl -n eshop scale deployment/frontend --replicas=1`. Argo CD brings a deleted one back by itself; if it does not, `scripts/cluster.sh argocd status` shows why.
5. After a bad update: roll back, [GITOPS](../GITOPS.md).
