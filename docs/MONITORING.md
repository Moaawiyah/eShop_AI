# Monitoring of the local cluster (SHOP-089)

Prometheus, Alertmanager, Grafana and kube-state-metrics beside the shop in kind; traces on demand
([ADR-0028](adr/0028-local-observability-and-watchdog.md)). Local only: no cloud, no public page, no message leaves the computer.

**Status:** written and checked without a cluster (`scripts/check_monitoring.sh`, part of the CI job `Helm charts`). **It has not
run in kind yet**, and the live proofs of section 6 are open. The Watchdog
(SHOP-090, [ARCHITECTURE](ARCHITECTURE.md) section 5.3) is part of the shop's chart and was not started in kind either.

## 1. Commands

All need a running cluster with the shop (`scripts/cluster.sh deploy`).

| Command | Effect |
|---|---|
| `scripts/cluster.sh monitoring up` | Loads the four images if needed, creates the Grafana password, applies `monitoring/` and waits until alerting works. Repeat it after a change |
| `scripts/cluster.sh monitoring status` | Pods and firing alerts. Exit 1 when alerting itself does not work |
| `scripts/cluster.sh monitoring ui` | Pages on `127.0.0.1` until Ctrl+C: Grafana 3001, Prometheus 9090, Alertmanager 9093, and Jaeger 16686 while tracing is on. User `admin`, password in the clipboard |
| `scripts/cluster.sh monitoring tracing on` / `off` | Collector and Jaeger, and the switch of the application. With `off` all traces are gone |
| `scripts/cluster.sh monitoring proofs [--only NAME]` | Section 6 |
| `scripts/cluster.sh monitoring down` | Removes the namespace with all data. The shop stays |

Mails arrive in Mailpit, like those of the shop ([runbooks](runbooks/README.md)).

- **A new Grafana password:** `kubectl -n monitoring delete secret grafana-secrets`, `monitoring up`, then
  `kubectl -n monitoring rollout restart deployment/grafana`.
- **Tracing and Argo CD:** `tracing on` sets a Helm parameter on the live Application, with the rights of the person who runs it.
  Its two connections to the Collector are approved in the API server all the time ([GITOPS.md](GITOPS.md) section 2.1).
  Until `off`, `argocd verify` reports this difference to Git. `argocd install` switches the application off again.

## 2. What runs

| Part | Memory: request | Limit | Seen in a container test | Why |
|---|---|---|---|---|
| Prometheus | 128 MiB | 320 MiB | about 50 MiB after minutes | Collects every 15 s, evaluates the rules |
| Grafana | 128 MiB | 320 MiB | 40 to 240 MiB, much of it file cache | Seven dashboards |
| Alertmanager | 32 MiB | 96 MiB | 16 MiB | Groups alerts, sends mail |
| kube-state-metrics | 32 MiB | 96 MiB | not run yet | Pods, restarts, limits |
| **Always on** | **320 MiB** | **832 MiB** | | |
| Collector, off by default | 48 MiB | 128 MiB | 26 MiB | Second filter for traces |
| Jaeger, off by default | 64 MiB | 256 MiB | 17 MiB almost empty | At most 2,000 traces, in memory |

The container test used the real settings and invented numbers for a few minutes on 2026-12-27. Prometheus grows with a day of
data; the live run has to measure it. The Watchdog belongs to the shop's chart: request 96 MiB, limit 256 MiB.

- **Data:** 24 hours or 512 MB. It is in the pod: a replaced Prometheus pod starts empty.
- **Argo CD does not manage the monitoring.** It would need rights in more namespaces, and its rights may not grow. So a manual
  change here is not undone by itself: `monitoring up` repairs it.
- **No memory per container.** That needs the kubelet's metrics and rights on nodes. The dashboards show the processes that report
  themselves; `scripts/cluster.sh status` shows the sum.

## 3. Who talks to whom

Everything is closed by default; one rule on each side for each line (`scripts/monitoring/network.py`,
`scripts/chart_checks/network.py`).

| From | To | Port |
|---|---|---|
| Prometheus | API, worker, Watchdog (namespace `eshop`) | 9464, 9465, 9466 |
| Watchdog | API, metrics port (`/ready`), never port 8000 | 9464 |
| Watchdog | PostgreSQL, Redis | 5432, 6379 |
| Prometheus | Argo CD's controller, only when it is installed | 8082 |
| Prometheus | Alertmanager, kube-state-metrics | 9093, 8080 |
| Grafana | Prometheus | 9090 |
| Alertmanager | Mailpit (namespace `eshop`) | 1025 |
| kube-state-metrics | Kubernetes API | 6443 |
| API, worker (only with tracing) | Collector, then Jaeger | 4318, 4317 |

The targets are fixed Services, so Prometheus needs no access to the Kubernetes API. Rights and hardening:
[SECURITY](SECURITY.md) section 16.2.

## 4. Dashboards

Files in `monitoring/grafana/dashboards/`: application overview (start here), Kubernetes workloads, API latency and errors,
database and Redis, workers and imports, assistant and Gatekeeper, Watchdog and incidents. Changes in the web page cannot be
saved. A test refuses a query with a metric, label or value that is not in the contract
([ARCHITECTURE](ARCHITECTURE.md) section 5.2).

An empty panel is not a zero: when a source cannot be read, its numbers are missing (panel "Numbers are current").

## 5. Alerts

Rules: `monitoring/prometheus/alerts.yml`; one page each: [runbooks](runbooks/README.md).

- **Missing data** never looks healthy and never fires by accident. A target that disappears is `TargetDown`; a source that
  cannot be read is `MetricsSourceFailing`; alerts that need the lost numbers keep their state.
- **The Watchdog is the only source** for workers, queue, dead letters, schedules, server connections and budgets. When it is
  missing or stuck, that is one alert, `WatchdogStale`.
- **Three cases of a missing worker:** stopped is `TargetDown` (`worker`), hanging is `WorkerStale` (`hung`), and one that has
  never run is `WorkerStale` (`never_started`, after 10 minutes).
- **One outage, one mail.** Alerts about a cause (`DependencyDown`, `TargetDown`, `DatabasePoolSaturated`, `WorkerStale`) silence
  those about their effects. Causes fire after 1 minute, effects after 2 or more. Lost work (`ImportFailed`,
  `DeadLettersGrowing`) is reported after the outage.
- **Mails:** 30 s after the first alert, the end within 5 minutes, a reminder after 4 hours.
- **The alert that always fires**, `AlertingHeartbeat`, shows that alerting works. Nothing outside the cluster watches for it:
  when the whole computer is off, nobody is told.
- **Limits:** a replaced Alertmanager pod forgets what it has sent. During an outage it can then repeat mails and also send some
  about the effects. `DeadLettersGrowing` ends an hour after the last dead letter; another one within that hour sends no second mail.

**Changing a rule:** change the rule, its test in `monitoring/prometheus/tests/` and its page, then run
`scripts/check_monitoring.sh`. The tests list everything that fires, at the start and at the end of each case.

## 6. Proofs

| Proof | State |
|---|---|
| Rules fire and end (promtool), and the tests notice nine kinds of broken rules | In CI |
| One outage with eight effects is one mail, and one at its end; a stopped worker is one mail and hides nothing else: real Alertmanager and Mailpit in containers | In CI |
| Dashboards load and every query answers; Grafana refuses anonymous visitors; pages load nothing from other hosts | By hand on 2026-12-27, containers with invented numbers and no internet |
| The Collector drops attributes, events, scopes and messages that are not on its list | By hand on 2026-12-27, one trace with forbidden values |
| Real causes in the cluster: alert, mail, recovery (`monitoring proofs`) | **Written, not run** |

`monitoring proofs` installs a throwaway copy of the shop and needs the cluster without the real one, like
`scripts/cluster.sh proofs`. `--only NAME` runs one cause. Without a live cause, tested with promtool only: a worker that never
started. Three causes need a trick, only in the copy: for `AiProviderErrors` and the slow assistant, the API starts with a command
that makes the mock provider wait and then fail; for the API that hangs, its process is stopped, again after each restart.

Causes that do not disturb each other run in one round (`scripts/monitoring/rounds.py`). A round waits only for old alerts with
the same name or with a silencing rule between them. The times are **estimates**, from the rules and a simulation with an
invented clock; the live run measures them.

| Round | Causes | Minutes |
|---|---|---|
| 1 | missing numbers, restarted worker, failing catalog | 0 to 5 |
| 2 | broken assistant, missed schedule, failed import, too many connections | 5 to 15 |
| 3 | mail catcher away, with the Watchdog, so that there is a mail to send | 23 to 34 |
| 4 | hanging API | 34 to 39 |
| 5 | no sign of life of the worker | 39 to 44 |
| 6 | Watchdog away, full pool, Redis away | 49 to 53 |
| 7 | worker away, slow catalog | 62 to 72 |
| 8 | database away | 82 to 85 |
| | The last alerts end, then the heartbeat proof | to about 97 |

Installation and removal come on top. One cause at a time, each after a quiet moment, would take about 210 minutes. A mail that
cannot be sent counts as failed only after 5.5 minutes (measured with the real Alertmanager), so `MonitoringPipelineFailing`
comes about 7 minutes after the first lost mail.

## 7. Removing

`scripts/cluster.sh monitoring down`. The network rules of the shop that let Prometheus in stay in the charts; without the
namespace `monitoring` they allow nobody. Cost: none.
