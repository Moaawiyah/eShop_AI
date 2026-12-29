# DependencyDown

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

The API or the Watchdog cannot reach PostgreSQL or Redis. The alerts about the effects are left out of the mails while this one fires.

## Trigger and end

Fires after 1 minute, reported by the readiness check of the API (`eshop_dependency_up`) or by the Watchdog. Ends 6 minutes after the recovery.

## Impact

`database`: the shop answers 503, jobs wait. `redis`: nobody can sign in, guest carts are missing, products are still shown.

## What to do

1. `kubectl -n eshop get pods`: is `postgres-0` or `redis` running and ready?
2. `kubectl -n eshop logs statefulset/postgres --tail=50` or `deployment/redis`.
3. `kubectl -n eshop describe pod postgres-0`: a full volume or `OOMKilled`?
4. The shop works, and only the Watchdog says `database` (`kubectl -n eshop logs statefulset/postgres` shows `password authentication failed for user "eshop_watchdog"`): the database is older than the Watchdog and lacks its account. Repair it: `scripts/cluster.sh secrets` ([GITOPS](../GITOPS.md) section 5, "The Watchdog\'s account"). Until then other alerts are silent, `MigrationFailed` too.
5. The API and the worker recover by themselves; do not restart them. Failed jobs are repeated, dead letters may follow: [DeadLettersGrowing](DeadLettersGrowing.md).
