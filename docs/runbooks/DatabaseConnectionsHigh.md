# DatabaseConnectionsHigh

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

PostgreSQL has more than 80% of its connections in use.

## Trigger and end

For 2 minutes. Ends below 80%. While the number cannot be read it keeps its state.

## Impact

None yet. At 100% new connections are refused and requests fail.

## What to do

1. Who holds them? `kubectl -n eshop exec statefulset/postgres -- psql -U postgres -c "select usename, application_name, state, count(*) from pg_stat_activity group by 1, 2, 3 order by 4 desc"`.
2. The pools allow 35 together, also during an update. More comes from somewhere else: an open shell, a proof, a test.
3. End a forgotten session with `select pg_terminate_backend(pid)`.
