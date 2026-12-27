# PodRestarting

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A container was restarted, or it cannot start.

## Trigger and end

Restart within the last 5 minutes, or waiting with `CrashLoopBackOff`, `ErrImageNeverPull` or `CreateContainerConfigError`, for 2 minutes. Ends about 5 minutes after the last restart.

## Impact

A short interruption. Permanent if the container never starts.

## What to do

1. `kubectl -n <namespace> describe pod <pod>`: the reason. `OOMKilled` means too little memory.
2. `kubectl -n <namespace> logs <pod> --previous`: the end of the old container.
3. `ErrImageNeverPull`: the image is not in the cluster: `scripts/cluster.sh images` or `monitoring up`.
4. `CreateContainerConfigError`: a Secret is missing: `scripts/cluster.sh secrets`.
