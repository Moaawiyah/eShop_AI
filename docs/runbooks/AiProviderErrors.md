# AiProviderErrors

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

More than 10% of the calls to a model provider fail.

## Trigger and end

At least 3 failed calls within 5 minutes, for 2 minutes. Calls that the customer cancelled do not count. Ends when the share falls.

## Impact

The assistant answers with keyword search. The shop itself does not need the provider.

## What to do

1. Dashboard "Assistant and Gatekeeper": which kind of error?
2. `authentication`: the key is wrong or missing. `rate_limited`: too many calls. `unavailable`, `timeout`: the provider has a problem; wait.
3. The assistant can be switched off in the back office (feature flags).
