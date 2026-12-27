# HighLatency

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

More than 5% of the requests of one area are slower than its target: `catalog` 0.3 s, `product` 0.2 s, `checkout` 0.5 s, `assistant` 1 s (NFR-PERF-001 to 003 and 007).

## Trigger and end

At least 20 requests within 5 minutes, for 5 minutes. Ends when the share falls.

## Impact

The shop or the assistant feels slow.

## What to do

1. Dashboard "API latency and errors": which route?
2. Dashboard "Database and Redis": are the pools full? Is an import running (dashboard "Workers and imports")?
3. `scripts/cluster.sh status`: is the computer itself short of memory?
4. For one slow request: `scripts/cluster.sh monitoring tracing on`, repeat it, look at the trace.
