# AiProviderErrors

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

More than 10% of the calls to a model provider fail.

## Trigger and end

At least 3 failed calls within 5 minutes, for 2 minutes. Calls that the customer cancelled do not count. Ends when the share falls, **and also when nobody calls the provider any more**: failed calls use up the budget too, and then the assistant stops asking. So an end does not prove that the provider works.

## Impact

The assistant answers with keyword search. The shop itself does not need the provider.

## What to do

1. Dashboard "Assistant and Gatekeeper": which kind of error?
2. `authentication`: the key is wrong or missing. `rate_limited`: too many calls. `unavailable`, `timeout`: the provider has a problem; wait.
3. Did the alert end? Dashboard "Assistant and Gatekeeper": are there successful calls again, or none at all?
4. The assistant can be switched off only with a setting, not in the back office: `features.assistant: false` in `deployment/helm/eshop-app/values-local.yaml` (it becomes `FEATURE_AI_ASSISTANT`), in a commit. Argo CD installs only commits, so changing the file alone does nothing: merge the commit to `main`, or for a test commit it locally and run `scripts/cluster.sh deploy --local HEAD`.
