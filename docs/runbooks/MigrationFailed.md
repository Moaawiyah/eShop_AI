# MigrationFailed

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The migration of the database before an update failed, hangs or cannot start. The update was not installed.

## Trigger and end

Two failed attempts, or one after which no other follows; an attempt that has waited or run for 6 minutes; or a container that cannot start, for example without its image (that is this alert and not [PodRestarting](PodRestarting.md)). Each for 2 minutes. One failed attempt followed by a good one is no alert. Ends when a migration succeeds or, after a revert, when Argo CD shows `eshop-app` as Synced. Until then it stays, also when the failed pods are gone. A migration that works for more than 8 minutes fires too, and ends the alert when it succeeds; at 10 minutes it is stopped.

## Impact

The shop keeps running in the old version, and a failed migration leaves no change in the database. No new version is installed until this is repaired.

## What to do

1. `kubectl -n eshop logs job/migrate`: the reason. No log: `kubectl -n eshop get pods -l app.kubernetes.io/component=migrate`, then `kubectl -n eshop describe pod <pod>`.
2. The mistake is in the commit: merge a fix or a revert, [GITOPS](../GITOPS.md) section 4.
3. The image is missing (`ErrImageNeverPull`): `scripts/cluster.sh images TAG`; the migration then starts by itself. Or merge a revert and run `scripts/cluster.sh argocd unblock`.
4. The cause was somewhere else, for example the database was away: repair it, then `scripts/cluster.sh argocd sync eshop-app` (a test source also needs its `--local REF` or `--revision BRANCH`). Argo CD gives a commit three tries, about 4.5 minutes.
