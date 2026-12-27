# DeadLettersGrowing

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

Jobs failed on their last attempt and are not repeated any more.

## Trigger and end

Fires at once and ends an hour after the last one, also when nobody has looked: the dashboard shows the number until somebody decides. A retry or discard does not end it sooner. A second one within the hour sends no second mail.

## Impact

This work, for example a mail, is not done.

## What to do

1. Back office, Jobs: open the dead letters and read the error.
2. Solve the cause, then retry. Discard only what nobody needs any more.
