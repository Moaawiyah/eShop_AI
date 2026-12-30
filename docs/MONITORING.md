# Monitoring of the local cluster (SHOP-089)

Prometheus, Alertmanager, Grafana and kube-state-metrics beside the shop in kind; traces on demand
([ADR-0028](adr/0028-local-observability-and-watchdog.md)). Local only: no cloud, no public page, no message leaves the computer.

**Status:** checked in CI (`scripts/check_monitoring.sh`, job `Cluster manifests (Monitoring)`) and run in the local cluster. On 2026-12-29 the
independent certification passed all causes of section 6 in one run on `a11437f`: **73 of 73 checks**. What was not
shown live is listed there too. The Watchdog (SHOP-090, [ARCHITECTURE](ARCHITECTURE.md) section 5.3) is part of the shop's chart.

## 1. Commands

All need a running cluster with the shop (`scripts/cluster.sh deploy`).

| Command | Effect |
|---|---|
| `scripts/cluster.sh monitoring up` | Loads the four images if needed, creates the Grafana password, applies `monitoring/` and waits until alerting works. Repeat it after a change |
| `scripts/cluster.sh monitoring status` | Pods and firing alerts. Exit 1 when alerting itself does not work |
| `scripts/cluster.sh monitoring ui` | Pages on `127.0.0.1` until Ctrl+C: Grafana 3001, Prometheus 9090, Alertmanager 9093, and Jaeger 16686 while tracing is on. User `admin`, password in the clipboard |
| `scripts/cluster.sh monitoring tracing on` / `off` | Collector and Jaeger, and the switch of the application. With `off` all traces are gone |
| `scripts/cluster.sh monitoring proofs [--only NAME]`, or `--services` | Section 6 |
| `scripts/cluster.sh monitoring down` | Removes the namespace with all data. The shop stays |

Mails arrive in Mailpit, like those of the shop ([runbooks](runbooks/README.md)).

- **A new Grafana password:** `kubectl -n monitoring delete secret grafana-secrets`, `monitoring up`, then
  `kubectl -n monitoring rollout restart deployment/grafana`.
- **Tracing and Argo CD:** `tracing on` sets a Helm parameter on the live Application, with the rights of the person who runs it.
  Its two connections to the Collector are approved in the API server all the time ([GITOPS.md](GITOPS.md) section 2.1).
  Until `off`, `argocd verify` reports this as differences to Git: the Application, its workloads and the two connections. Its advice,
  `argocd sync`, is wrong here: it would take the setting out of the pods and Argo CD would put it back. `tracing off` ends it. `argocd install` switches the application off again.

## 2. What runs

| Part | Memory: request | Limit | Highest measured: own memory / with file cache | Why |
|---|---|---|---|---|
| Prometheus | 128 MiB | 256 MiB | 69 / 164 MiB | Collects every 15 s, evaluates the rules |
| Grafana | 128 MiB | 384 MiB | 191 / **320 MiB, its limit until 2026-12-29** | Seven dashboards |
| Alertmanager | 32 MiB | 96 MiB | 18 / 62 MiB | Groups alerts, sends mail |
| kube-state-metrics | 32 MiB | 96 MiB | 12 / 69 MiB | Pods, restarts, limits |
| **Always on** | **320 MiB** | **832 MiB** | | |
| Collector, off by default | 48 MiB | 128 MiB | 26 MiB in a container test | Second filter for traces |
| Jaeger, off by default | 64 MiB | 256 MiB | 17 MiB almost empty, in a container test | At most 2,000 traces, in memory |

Measured in the cluster on 2026-12-28, once a minute, during the proofs and 13 minutes of demo traffic with the dashboards opened
14 times, and in a short run on 2026-12-29. The Watchdog belongs to the shop's chart: request 96 MiB, limit 256 MiB.

- **Grafana used all of its former limit of 320 MiB.** About 180 to 190 MiB are its own, the rest is file cache, which the kernel takes back when it is needed. In
  that test nothing had to wait for memory. Before, its image started 15 data sources that nobody uses, each as a process of its own; Grafana then
  read its files again and again, and once Kubernetes restarted it because it did not answer. `disable_plugins` in
  `monitoring/grafana/grafana.ini` switches them off. The restart did not come back in any later trial, **not even with the old settings**, so
  it is not shown that this prevents the restart.
- **320 MiB were tight for Grafana in a fresh cluster.** On 2026-12-29 its first pod used the whole limit from the start and read its
  files again and again while the dashboards were opened; after 7 seconds four panels of the seventh dashboard were still empty. It was not
  restarted or ended. The better test above used a replaced pod in a cluster that had run for hours, so it was too favourable.
  Since then 64 MiB moved from Prometheus (peak 164 of 320 MiB) to Grafana; the total is unchanged. **That did not end the reading:** in a
  fresh cluster (2026-12-29, all seven dashboards three times) Grafana with 384 MiB again used its whole limit and read 26 million pages a second
  time, 107 GB from the disk in about 7 minutes. Its own memory was 141 to 174 MiB. It worked all the same: 21 of 21 pictures complete, 104 to
  106 s for each round, about 5 s of waiting in all, no restart. The likely reason is the disk of Docker's virtual machine, which reads 8 MiB ahead for each missing
  page of a program file of 472 MB; this was not tested with another setting. Prometheus with 256 MiB: its own memory
  at most 61 MiB; with file cache it reached the limit once, in a session of 40 minutes. No restart.
- **Prometheus after a whole day is not measured.** The longest run was 98 minutes, with at most 167 of 256 MiB and no restart; after 36 minutes with the real shop it had 2,821 series.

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

- **Missing data** never looks healthy and never fires by accident. A target that disappears is `TargetDown`; one that
  answers without its numbers is `MetricsSourceFailing`, for example kube-state-metrics without rights. An alert that already fires
  stays until its numbers are back and good.
- **The Watchdog is the only source** for workers, queue, dead letters, schedules, server connections and budgets. When it is
  missing or stuck, that is one alert, `WatchdogStale`.
- **Three cases of a missing worker:** stopped is `TargetDown` (`worker`), hanging is `WorkerStale` (`hung`), and one that has
  never run is `WorkerStale` (`never_started`, after 10 minutes).
- **A part of the shop without enough ready pods** is `WorkloadUnavailable` after 3 minutes, also when it has no metrics of its own
  (storefront, Redis, Mailpit) or was set to 0 pods.
- **A failed migration** is `MigrationFailed` after about 3 minutes: both attempts failed, or it hangs or cannot start. The numbers
  of its pods are enough, so kube-state-metrics needs no right on Jobs. It ends with the next good migration, or after a revert when
  Argo CD has nothing left to do. A limit: if somebody runs `argocd sync` by hand on a version that is already installed and its migration
  fails, there is no alert, because the cluster matches Git; the command itself reports it.
- **One outage, one mail.** An alert about a cause (`DependencyDown`, `TargetDown`, `DatabasePoolSaturated`, `WorkerStale`,
  `WatchdogStale`, `WorkloadUnavailable`) silences those about its own effects and no others. The whole table, with reasons, is
  `tests/monitoring/silence.py`; a test compares it with the real Alertmanager. Causes fire after 1 minute, effects after 2 or more. Lost work (`ImportFailed`,
  `DeadLettersGrowing`, `MigrationFailed`) is reported after the outage.
- **Mails:** 30 s after the first alert, the end within 5 minutes, a reminder after 4 hours. Each dependency
  (`DependencyDown`), program (`TargetDown`), container (`WorkloadUnavailable`, `PodRestarting`), finding (`WatchdogFinding`) and source
  (`MetricsSourceFailing`) has mails of its own, so a second problem is reported after 30 s too. The other alerts of one name share their mails, at
  most one every 5 minutes: three late schedules or slow routes are one mail, and a second one can come up to 5 minutes late.
  **The price:** one cause that restarts everything, such as a restart of the computer, can give one `PodRestarting` mail for each container, up to 7
  for the shop, and a program that loses several kinds of numbers one mail for each.
- **No mail is repeated when another outage ends.** Until 2026-12-29 that happened (seen in the cluster for `WorkloadUnavailable`): a silence covered only
  a part of a shared mail, and its end brought an alert back that was already over. Now every name that can be silenced in part has separate
  mails, and a test demands it of every new silence. The other names are always silenced as a whole, which repeats nothing (tried in containers with `HighLatency` and `ScheduleOverdue`).
- **The alert that always fires**, `AlertingHeartbeat`, shows that alerting works. Nothing outside the cluster watches for it:
  when the whole computer is off, nobody is told.
- **Limits:** a replaced Alertmanager pod forgets what it has sent. During an outage it can then repeat mails and also send some
  about the effects. `DeadLettersGrowing` ends an hour after the last dead letter; another one within that hour sends no second mail. `AiProviderErrors` also ends when the budgets stop the
  calls while the provider is still down.
- **kube-state-metrics reaches one fixed address,** that of the Kubernetes API. It changes when Docker gives the node another one, for
  example after a restart. Then its numbers are missing or stand still until `scripts/cluster.sh monitoring up` has filled in the new one.

**Changing a rule:** change the rule, its test in `monitoring/prometheus/tests/` and its page, then run
`scripts/check_monitoring.sh`. The tests list everything that fires, at the start and at the end of each case.

## 6. Proofs

| Proof | State |
|---|---|
| Rules fire and end (promtool), and the tests notice more than 50 kinds of broken rules | `scripts/check_monitoring.sh`, in CI |
| One outage with eight effects is one mail, and one at its end; every cause silences exactly the effects in the table: real Alertmanager and Mailpit in containers | `scripts/check_monitoring.sh`, in CI |
| Two outages of one name: the second mail does not wait, and none is repeated; with the settings from before 2026-12-29 the repeated mail is found | `scripts/check_monitoring.sh`, in CI. In the cluster on 2026-12-29: no repeated mail in the complete run on `a11437f`; before the correction there was one in each of two runs |
| Dashboards load and every query answers; Grafana refuses anonymous visitors; pages load nothing from other hosts | By hand on 2026-12-27, containers with invented numbers and no internet |
| The Collector drops attributes, events, scopes and messages that are not on its list | By hand on 2026-12-27, one trace with forbidden values |
| Real causes in the cluster: alert, mail, recovery (`monitoring proofs`) | 2026-12-29, certification on `a11437f`: **73 of 73** checks in one run, 98.7 minutes, no part repeated. Details below |
| The three metrics Services in the real shop: rights of Argo CD, connections, numbers compared with PostgreSQL (`monitoring proofs --services`) | 2026-12-29: 204 of 204 checks, after demo traffic with 37 orders, and again in the certification on `478bf07` and `a11437f` with 28 orders. A first run on 2026-12-28 had a search for IDs that was too weak ([SECURITY](SECURITY.md) section 16.1, condition 6) |

`monitoring proofs --services` is the only proof that uses the real shop. It needs `monitoring up`, starts three pods and
one network rule in `monitoring` and removes them again, also when it is interrupted ([SECURITY](SECURITY.md) section 16.1). It leaves two finished
clean-up jobs behind and creates no account and no order. **Nobody may use the shop while it runs:** it counts its own visits exactly, and
one more fails the check. It keeps the three answers of the metrics Services in `.cluster/eshop/metrics-answers` until `cluster.sh down`
or the next run; the command to search them again is at the top of `scripts/monitoring/metrics_private.py`.

**Don't run it right after an update during which customers ordered: the comparison of orders can then fail although no order is lost.**
Prometheus counts for each process, the query in PostgreSQL counts by time since the newest process started. For about 3 seconds the old and the new pod
both take orders, and those of the old pod are missing in the first number. Measured on 2026-12-29: Prometheus 21, PostgreSQL 27; the six are exactly the orders
that the old pod took after the new process had started, and all 45 orders of the test are in the database. To get a comparison that counts, replace the API pod while nobody orders, order again, then run it.

`monitoring proofs` installs a throwaway copy of the shop and needs the cluster without the real one, like
`scripts/cluster.sh proofs`. `--only NAME` runs one cause. Three causes need a trick, only in the copy: for `AiProviderErrors` and the slow assistant, the API starts with a command
that makes the mock provider wait and then fail; for the API that hangs, its process is stopped, again after each restart.

Causes that do not disturb each other run in one round (`scripts/monitoring/rounds.py`). A round waits only for old alerts with
the same name or with a silencing rule between them. Measured in the certification on 2026-12-29 (`a11437f`), in seconds after the
cause began:

| Round | Cause | Alert: fires after |
|---|---|---|
| 1 | mail catcher away | `WorkloadUnavailable` (mailpit) 198, `MonitoringPipelineFailing` 599 |
| 2 | hanging API | `TargetDown` (api) 91, `WatchdogFinding` (api) 183 |
| 3 | failed migration | `MigrationFailed` 163 |
| 3 | missing numbers | `MetricsSourceFailing` (database) 163 |
| 3 | restarted worker | `PodRestarting` (worker) 208 |
| 3 | failing catalog | `HighErrorRate` 162 |
| 4 | broken assistant | `AiProviderErrors` 153, `HighLatency` (assistant) 437 |
| 4 | missed schedule | `ScheduleOverdue` 336, `WorkloadUnavailable` (worker) 290 |
| 4 | failed import | `ImportFailed` 21, `DeadLettersGrowing` 36 |
| 4 | too many connections | `DatabaseConnectionsHigh` 152 |
| 5 | no sign of life of the worker | `WorkerStale` (hung) 163 |
| 5 | storefront away | `WorkloadUnavailable` (frontend) 203 |
| 6 | worker away | `TargetDown` (worker) 92, `WatchdogFinding` (queue) 483 |
| 6 | slow catalog | `HighLatency` (catalog) 330 |
| 7 | Watchdog away | `WatchdogStale` 133 |
| 7 | full pool | `DatabasePoolSaturated` (api) 76 |
| 7 | Redis away | `DependencyDown` (redis) 76 |
| 8 | database away | `DependencyDown` (database) 71 |

**A complete run takes about 100 minutes** (98.7 measured). One cause at a time would take about 240 minutes (estimate).

**Runs before it did not pass as a whole:** 64 of 66 on 2026-12-28, because the proof did not expect the second, correct alert of the missed
schedule; 72 of 73 on 2026-12-29 (`478bf07`), because one mail came twice. Both are corrected (section 5 has the mails).

**Three alerts do not follow "fires, is mailed, ends":**

- **`WatchdogFinding` fired and ended, but no mail was sent.** It came up live only as an effect: of the hanging API and of the stopped worker. There
  `TargetDown` silences it, as intended. When only the Watchdog finds something, for example a budget that is nearly used up or a queue that grows while the
  worker runs, a mail is sent. That is shown with the real Alertmanager in a container (`test_mail.py`, for the budgets), not live.
- **`AlertingHeartbeat`** never ends, by design. It sends one mail at the start and no mail about an end.
- **`DeadLettersGrowing`** looks back one hour. The proof moves its failed job two hours into the past, so its end was seen, but not after a real hour.

While the mail catcher is away, no mail can arrive: the proof checks its two alerts and their end, not their mails.

**Not shown in the cluster,** only with promtool: `MigrationFailed` for a migration that hangs, whose image is missing, or that ends by a revert in Argo CD;
`HighLatency` for the product page and the checkout; `WorkerStale` (`never_started`); `MetricsSourceFailing` for every source except the database, so also kube-state-metrics without rights.

A mail that
cannot be sent counts as failed only after 5.5 minutes (measured with the real Alertmanager), so `MonitoringPipelineFailing`
comes about 7 minutes after the first lost mail; that is the one about Mailpit itself.

## 7. Removing

`scripts/cluster.sh monitoring down`. The network rules of the shop that let Prometheus in stay in the charts; without the
namespace `monitoring` they allow nobody. Cost: none.
