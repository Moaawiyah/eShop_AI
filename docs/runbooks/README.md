# Runbooks

One page for each alert of the local cluster (SHOP-089). How the monitoring works: [MONITORING](../MONITORING.md).
Every mail contains the link to its page. A test compares this folder with the alert rules.

The commands need the cluster's own configuration: `export KUBECONFIG=$PWD/.cluster/eshop/kubeconfig`. Mails arrive in
Mailpit: `kubectl -n eshop port-forward --address=127.0.0.1 deployment/mailpit 8025`, then <http://127.0.0.1:8025>.

| Alert | Severity | Meaning |
|---|---|---|
| [TargetDown](TargetDown.md) | critical for the API and the worker, warning for the rest | Prometheus gets no metrics from a process, or a process that must exist is not known any more. |
| [DependencyDown](DependencyDown.md) | critical | The API or the Watchdog cannot reach PostgreSQL or Redis. |
| [WorkloadUnavailable](WorkloadUnavailable.md) | critical, warning for Mailpit and the Watchdog | Fewer pods of a part of the shop are ready than wanted, or none. |
| [DatabasePoolSaturated](DatabasePoolSaturated.md) | critical | A process uses more than 90% of the connections that its own pool may open. |
| [WorkerStale](WorkerStale.md) | critical | The label `state` says which case it is. |
| [HighErrorRate](HighErrorRate.md) | critical | More than 1% of the API requests are answered with 5xx (NFR-PERF-004). |
| [HighLatency](HighLatency.md) | warning | More than 5% of the requests of one area are slower than its target: `catalog` 0.3 s, `product` 0.2 s, `checkout` 0.5 s, `assistant` 1 s (NFR-PERF-001 to 003 and 007). |
| [AiProviderErrors](AiProviderErrors.md) | warning | More than 10% of the calls to a model provider fail. |
| [DatabaseConnectionsHigh](DatabaseConnectionsHigh.md) | warning | PostgreSQL has more than 80% of its connections in use. |
| [PodRestarting](PodRestarting.md) | warning | A container was restarted, or it cannot start. |
| [MigrationFailed](MigrationFailed.md) | warning | The migration of the database before an update failed, hangs or cannot start. |
| [ScheduleOverdue](ScheduleOverdue.md) | warning | A planned run of a schedule is missing although a worker is alive. |
| [WatchdogFinding](WatchdogFinding.md) | critical for the API, warning for the rest | The Watchdog reports the API as failed, or the queue, the jobs or the Gatekeeper as degraded or failed. |
| [MetricsSourceFailing](MetricsSourceFailing.md) | warning | A program answers, but some of its numbers are missing. |
| [WatchdogStale](WatchdogStale.md) | warning | The Watchdog does not run, or it has not completed a round for 2 minutes. |
| [ImportFailed](ImportFailed.md) | warning | At least one product import failed for good. |
| [DeadLettersGrowing](DeadLettersGrowing.md) | warning | Jobs failed on their last attempt and are not repeated any more. |
| [MonitoringPipelineFailing](MonitoringPipelineFailing.md) | critical | Prometheus cannot evaluate rules or hand alerts over, or Alertmanager cannot send mail. |
| [AlertingHeartbeat](AlertingHeartbeat.md) | none | This alert always fires. |
