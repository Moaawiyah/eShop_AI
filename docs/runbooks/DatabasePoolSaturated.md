# DatabasePoolSaturated

Severity: critical. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A process uses more than 90% of the connections that its own pool may open. New requests wait and then fail.

## Trigger and end

Fires after 1 minute, judged for each process on its own. Ends 6 minutes after the use falls.

## Impact

Requests are slow or answered with 503. After 2 seconds without a free connection the numbers of the database are missing too (worker, dead letters, server connections): do not read a gap as good news.

## What to do

1. Dashboard "Database and Redis": which process, since when?
2. Look for slow or blocked statements: `kubectl -n eshop exec statefulset/postgres -- psql -U postgres -d eshop -c "select state, wait_event_type, now() - query_start as age, left(query, 80) from pg_stat_activity where datname = 'eshop' order by age desc nulls last limit 10"`.
3. Find the cause before you enlarge the pool: all pools together have to stay below 80 connections (checked by the chart tests).
