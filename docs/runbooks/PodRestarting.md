# PodRestarting

Severity: warning. Rule: `monitoring/prometheus/alerts.yml`. Commands: [overview](README.md).

## What it means

A container was restarted, or it cannot start. The migration is not meant: [MigrationFailed](MigrationFailed.md).

## Trigger and end

Restart within the last 5 minutes, or waiting with `CrashLoopBackOff`, `ErrImageNeverPull`, `ErrImagePull`, `ImagePullBackOff`, `InvalidImageName`, `CreateContainerConfigError`, `CreateContainerError` or `RunContainerError`, for 3 minutes. Ends about 5 minutes after the last restart. While a part of the shop has too few ready pods, only [WorkloadUnavailable](WorkloadUnavailable.md) sends a mail. All containers share their mails, and in a rare case one comes twice ([MONITORING](../MONITORING.md)).

## Impact

A short interruption. Permanent if the container never starts.

## What to do

1. `kubectl -n <namespace> describe pod <pod>`: the reason. `OOMKilled` means too little memory.
2. `kubectl -n <namespace> logs <pod> --previous`: the end of the old container.
3. `ErrImageNeverPull`, `ErrImagePull`, `ImagePullBackOff`, `InvalidImageName`: the image is not in the cluster or its name is wrong: `scripts/cluster.sh images`, or `scripts/cluster.sh monitoring up` for the monitoring.
4. `CreateContainerConfigError`: a Secret or ConfigMap is missing: `scripts/cluster.sh secrets`. `CreateContainerError`, `RunContainerError`: the command or a volume is wrong; `kubectl describe` names it.
