# ImportFailed

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

At least one product import failed for good.

## Trigger and end

Fires at once and ends 15 minutes after the last failed import. Two counters are asked, because the counter of the imports misses one whose worker died during the last attempt.

## Impact

The products of that file were not added or updated.

## What to do

1. Back office, Imports: the import lists its errors by row.
2. Correct the file and start a new import, or retry the job when the reason was an outage.
