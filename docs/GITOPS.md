# GitOps with Argo CD (local cluster)

> **Status (2026-12-29): run in the local cluster (SHOP-087).** First deployment, promotion, repair of manual changes, rollback, a
> failed migration, missing images, pods that don't start until "Degraded" (about 10 minutes; an object removed in the same
> commit stays until the new pods work), a silent database and a missing Git server during a sync, and uninstalling and
> installing again were tried with `--local`. The certification then deployed `main` from GitHub into two new clusters
> and took a release back with a real pull request (section 5). An outage of GitHub itself while Argo CD follows `main` is not tried.

Argo CD runs in the local kind cluster and makes it equal to the `main` branch on GitHub. To change what runs, you merge
a pull request. Design and reasons: [ARCHITECTURE.md](ARCHITECTURE.md) section 10.5b and
[ADR-0027](adr/0027-local-kubernetes-topology.md). Cluster basics: [DEVELOPMENT.md](DEVELOPMENT.md) section 7.4.

## 1. First deployment

One command creates everything from zero. It needs the tools of DEVELOPMENT 7.4 (`scripts/cluster.sh tools --install`).

```bash
scripts/cluster.sh deploy
```

It creates the cluster, builds, scans and loads the images of the tag in Git, creates the Secrets, installs Argo CD, and
deploys first `eshop-data` and then, once the database is healthy, `eshop-app`. The storefront is then on
`http://127.0.0.1:30080`. The command can be repeated. The steps one by one:

```bash
scripts/cluster.sh up
scripts/cluster.sh images "$(scripts/cluster.sh argocd tag)"
scripts/cluster.sh secrets
scripts/cluster.sh argocd install
scripts/cluster.sh argocd verify
```

| Command (`scripts/cluster.sh argocd ...`) | What it does |
|---|---|
| `status` | Source, sync and health of both Applications, and the pods of Argo CD |
| `verify [--wait SECONDS]` | Compares the cluster with Git: commit, health, the definition of the Applications, the image of every pod of backend, worker and frontend, the content of the shop's workloads, Services, network policies and ConfigMaps, the names of other objects (section 3), the rules of the API server, and Argo CD itself ([SECURITY.md](SECURITY.md) section 16.1). Exit code 1 on any difference, also while `argocd ui` runs |
| `ui` | Opens the web page on `http://127.0.0.1:8080` until Ctrl+C. User `admin`; the password is copied to the clipboard and never shown |
| `admission` | Applies the rules of the API server for Services and network policies (section 2.1). `secrets` and `install` do it too |
| `unblock` | Ends a sync that waits for a missing image, so that a merged revert is deployed at once. Refuses if a migration may have started. `cluster.sh images` waits meanwhile; do not load images past the script (`kind load`) at the same time |
| `sync APPLICATION [--revision BRANCH \| --local REF]` | Starts a sync by hand, needed after a failed one or to remove an addition by hand (see Drift in section 3) |
| `proofs --local REF` | Tries forbidden changes and connections, on a test source only (section 6) |
| `uninstall` | Removes Argo CD. The application and its data stay |

## 2. Releasing a new version (promotion)

Argo CD cannot build or load images, and Kubernetes never pulls them here. So the images come first and the tag second.

1. The code is merged to `main`. Take that commit.
2. `scripts/cluster.sh argocd promote COMMIT` builds both images from the commit, scans them, loads them into the cluster,
   checks that they are there, and only then writes the tag into `deployment/helm/eshop-app/values-image.yaml`. It refuses
   a commit that is not on `main`.
3. Commit this one line on a branch and open a pull request. Before merging, `scripts/cluster.sh argocd check` confirms
   that the images of the tag in the checkout are in the cluster.
4. After the merge, Argo CD notices the change within about three minutes: it runs the migration, then replaces the pods.
   `scripts/cluster.sh argocd verify --wait 900` asks it to look at once and waits for the result.

Change `eshop-data` (database, Redis, network rules) in a separate pull request and wait for it to be healthy. Both
Applications follow the same commit, so in one pull request they would change at the same time.

### 2.1 Changing a Service or a network connection

The API server refuses every Service and NetworkPolicy that is not approved ([SECURITY.md](SECURITY.md) section 16.1). A commit
alone therefore cannot add one. In one pull request, change:

1. the chart,
2. the hand-written list: `APPROVED` in `scripts/chart_checks/services.py`, or `scripts/chart_checks/network.py` for a connection.

The rules of the API server are made from these lists, and CI fails while a list and the charts differ. A connection has one
peer, in `eshop` or in one named namespace, and one TCP port. A policy of another shape needs its own rule in
`deployment/kubernetes/admission.yaml`; until then the script refuses to make the rules.

A connection that exists only sometimes belongs in `approved()` of `network.py`: the API server then knows it all the time, and
the charts are checked in both states. So far these are the two for traces.

After the review and before the merge, run `scripts/cluster.sh argocd admission` on the branch. Then merge. In between, the old
objects keep working, but changes to them are refused, and `verify` reports them. If you merged first, the sync fails; run the
command and then `scripts/cluster.sh argocd sync APPLICATION`. A rollback goes the same way: first the rules of the older
commit, then the revert.

## 3. What is automatic

| Setting | `eshop-data` | `eshop-app` |
|---|---|---|
| Sync after a merge | Yes | Yes |
| Undo manual changes (self-heal) | Yes | Yes |
| Remove what is no longer in Git (prune) | **No** | Yes, except the volume with the product images, Services and the default deny |
| Repeats of a failed sync | 3 | 2 (a migration may take 10 minutes) |

A Service or default-deny policy that disappears from Git stays, and the Application is then "OutOfSync". If it is really no
longer wanted, delete it with `kubectl`.

The database volume is not in Git at all; the StatefulSet creates it. Argo CD has no right to delete a volume or the
StatefulSet, whatever Git or the web page says. Redis has no volume: it is a cache and session store, and a restart
signs everybody out.

**What starts a sync:** a difference in a Deployment, Service or another object. A commit that changes only the migration Job is
shown as "Synced" and does not run it. A new image tag always changes the Deployments too, so its migration runs.

**Drift:** if you change or delete something that is in Git, Argo CD sets it back. That repair does not run the migration. The
first repair starts at once, repeated ones after 2, 6 and 18 s, and then always after 20 s (`controller.self.heal.backoff.cap.seconds`);
new pods need their own time to start on top. Measured on 2026-12-28, each object deleted five times, 3 s after its last return: a
network policy was back after 0.3, 0.3, 3, 15 and 17 s, the worker's Deployment after 0.3, 0.3, 2, 15 and 17 s. With Argo CD's default of
300 s, a policy that was deleted four times came back after 0.6, 53, 162 and 300 s. The count starts again with the next commit.
A cluster that existed before this setting needs, after `argocd install`, a new controller pod to read it:
`kubectl -n argocd delete pod -l app.kubernetes.io/name=argocd-application-controller`.

**Additions are different.** Argo CD compares only the fields that Git names. It neither repairs nor shows something that is added to
an existing object, for example another container, a variable or `sessionAffinity`: the Application stays "Synced", and a normal
sync keeps it. `argocd verify` finds it, and `scripts/cluster.sh argocd sync APPLICATION` removes it: after the sync has written its
objects and before it waits for healthy pods, because the addition may be what keeps them from starting. The pods concerned restart.
Measured on 2026-12-28 until everything was healthy again: 62 s for three additions at once, 23 s for a container without an image in
the worker, 11 s for one in PostgreSQL. While the pod of PostgreSQL is broken or restarts, the shop answers 503.
`sync` changes nothing if the Application follows another source or commit than the command names, so a test source needs its `--local`
or `--revision` here too. It removes nothing while another update runs, and ends with an error if something could not be compared.

What `verify` compares in the namespace of the shop:

| | |
|---|---|
| Whole content (`spec`, `data` and so on) | Deployments, StatefulSets, Services, network policies, ConfigMaps |
| Name only | Secrets, service accounts, volume claims, quotas, limit ranges, Ingresses, disruption budgets, autoscalers. What is right without being in a chart stands in `scripts/gitops/extras.py` |
| Pods and what starts them | Belong to a workload in Git, and have no debug container |
| **Not compared** | Labels, annotations, finalizers and owners of an object itself (those of its pod template are); the content of `Job/migrate` and of everything under "Name only"; other kinds, for example Leases and Events |

An object that is not in Git is never deleted: `verify` names it, and you delete it by hand.

Argo CD could notice more with Server-Side Diff (`controller.diff.server.side: "true"`, or for one Application the
annotation `argocd.argoproj.io/compare-options: ServerSideDiff=true`). It is not switched on: it is not tried here, and it finds only
what a server-side apply would change, so an added field that belongs to somebody else can stay unseen.

**Secrets** are not in Git. `scripts/cluster.sh secrets` creates and rotates them. Argo CD can neither read nor delete
them. After a rotation the script restarts the workloads by itself; Argo CD does not see that as a difference.

**What "Healthy" means:** the pods of the current version started. The backend needs the database only to start, so during a
later outage it stays ready and answers 503. The worker does become unready, so `eshop-app` shows "Progressing" and
`verify` names the worker. Argo CD changes nothing then, because the objects still match Git.

## 4. When something goes wrong

| Situation | What happens | What to do |
|---|---|---|
| The migration fails | Nothing else is changed, the old version keeps running. After the repeats, about 4.5 minutes, Argo CD stops trying this commit. With the monitoring, `MigrationFailed` fires | `kubectl -n eshop logs job/migrate`. Merge a fix, or revert. If the cause was outside Git: `argocd sync eshop-app` |
| `ErrImageNeverPull` | The tag was merged without its images. The migration cannot start, so nothing else is changed and all old pods keep running, the worker too | `scripts/cluster.sh images TAG`; the migration then starts by itself. Or merge a revert and run `scripts/cluster.sh argocd unblock`; without it Argo CD reads the revert only after the migration's limit of 10 minutes |
| The migration succeeds, but the new pods don't start | Backend and frontend: the old pods keep serving. **The worker is down**, because its old pod stops before the new one starts. See below | Roll back at once (section 5), look for the mistake afterwards |
| GitHub cannot be reached | Everything keeps running; nothing new is deployed | Wait |
| The database is down during a sync | The migration waits a minute, twice, and the sync is repeated | Repair the database, then `argocd sync eshop-app` if it gave up |
| An Application was changed in the cluster | Argo CD does not repair its own Applications; `verify` reports it | `argocd install` |
| Everything is broken | | `scripts/cluster.sh down`, then `scripts/cluster.sh deploy`. **This deletes the database** |

**An update that fails after a good migration.** Argo CD reports "Synced" as soon as the objects are applied, and "Degraded"
after 10 minutes without a ready pod. It neither returns to the old version (Helm's `--rollback-on-failure` has no
counterpart) nor tries again: the cluster already matches Git, so self-heal has nothing to do. What to do:

1. `scripts/cluster.sh argocd verify` names the pods and the reason; `kubectl -n eshop logs <pod>` shows more.
2. Roll back (section 5). `argocd sync` does not help, because it applies the same version again. `kubectl rollout undo` and
   `helm rollback` don't either: self-heal undoes them.
3. `kubectl -n eshop rollout status deployment/worker` confirms that the worker runs again. Mail and other jobs waited in
   the database meanwhile; nothing is lost.

If the same commit also removes an object, Argo CD waits for the new pods before it deletes the old object. It then reads the
rollback only after those 10 minutes. So remove objects in a separate pull request.

## 5. Rollback

For whoever is on duty. The goal is 15 minutes from the decision until the older version runs (AC-053). With the slowest times seen it takes
**14.0 minutes if the release's tag was merged alone**, one minute under the goal, and **19.3 minutes, over the goal, with application code**. The time of a person (2 minutes) is assumed.
**Measured once with real pull requests, on 2026-12-29, for a tag alone: 9.6 minutes** with prepared steps, about 11.6 with 2 minutes for a person. With application code it is not measured.

### Decide first

| Situation | Do this |
|---|---|
| New pods don't start, or customers see errors since the release | Roll back now, look for the mistake afterwards |
| The database, Redis or the computer itself is down | **Don't roll back.** The older version needs them too. Repair them ([section 4](#4-when-something-goes-wrong)) |
| Only the assistant or an import fails | **Don't roll back.** The shop sells without them |
| The release removed or renamed a column or table that the older version uses (the "contract" step) | **Don't roll back.** The older version would fail on every request. Merge a fix |
| The newer version has written wrong data | A rollback stops it but repairs nothing. Roll back, then correct the data in a reviewed change |
| The release before the last one is wanted | Only if every migration since then is of the first kind (expand). Go back one release at a time |

Not sure about the migrations? Look at what the release added. Only new tables, new columns that may be empty, indexes and
rights are safe:

```bash
git diff --stat OLD_TAG NEW_TAG -- backend/migrations/versions    # the two tags of values-image.yaml
```

### Do it

1. Write down the time, and the tag that runs now: `git show origin/main:deployment/helm/eshop-app/values-image.yaml`.
2. Open the pull request of the release on GitHub and choose **Revert**. If the release came in several pull requests (tag,
   chart, settings), revert them in one, the last first.
3. On the branch of the revert: `scripts/cluster.sh argocd check`. If the older images are missing, run
   `scripts/cluster.sh images OLD_TAG` first; it builds and scans them and takes some minutes.
4. Merge the revert. Argo CD looks into Git every three minutes and then deploys the older images.
5. If the release waits for a missing image (`ErrImageNeverPull`), also run `scripts/cluster.sh argocd unblock`. Otherwise
   Argo CD reads the revert only after 10 minutes.
6. `scripts/cluster.sh argocd verify --wait 900` ends without an error when the older version runs everywhere.
7. Place an order with the simulated payment, and look at `kubectl -n eshop rollout status deployment/worker`.

**How long it takes, from the decision:**

| Part | Tag alone | With application code | Where the number is from |
|---|---|---|---|
| Steps 1 to 4: decide, open the pull request, check the images, merge it | 2 min | 2 min | Assumed |
| Required checks | up to 7.7 min | up to 13.0 min | Tag alone: 461 s in the real rollback of 2026-12-29, 4.9 to 6.0 min in other runs. With application code: CI runs of 2026-12-26 to 28 (8.7 to 13.0) |
| Argo CD looks into Git | up to 3 min | up to 3 min | Its setting. `scripts/cluster.sh argocd verify --wait 900` right after the merge asks it at once |
| The older version runs, compared with Git | up to 1.3 min | up to 1.3 min | Measured on 2026-12-29: 9.5 to 78.2 s in eight rollbacks |
| Together, with the slowest times seen | **14.0 min** | **19.3 min** | The goal is 15 |

**The real rollback.** Pull request #201 released a tag, #202 took it back on 2026-12-29. From the decision to a clean `argocd verify`, with a paid order before it:

| Part | Seconds |
|---|---|
| GitHub: decision to merge, 461 of them for the required checks | 476 |
| Argo CD: until it saw the merge, without being asked | 67 |
| Argo CD: the sync, with the migration | 11 |
| Kubernetes: until the last new pod was ready | 5 |
| Application: until a paid order and a clean `verify` | 16 |
| Together | **575 (9.6 min)** |

The commands were prepared and the merge followed 7 s after the last check. A person needs longer: with the 2 minutes assumed above, 11.6 minutes. It is one measurement,
and one of a tag alone.

**The rule: merge the tag of a release alone, in a pull request of its own,** as `argocd promote` asks for. Only then does a rollback keep to the goal:
revert only that pull request. A revert that also touches `backend/` or `frontend/` runs every check, and with the slowest checks seen it takes longer than the goal.
A repeated check adds its whole time again.

**GitHub is slow or down.** The shop keeps running, and without a bad release there is nothing to do but wait. If the bad release
already runs, take the older commit from this computer instead (its images must be in the cluster: `scripts/cluster.sh images OLD_TAG`):

```bash
scripts/cluster.sh argocd install --local OLD_COMMIT    # the last commit of main before the release; no pull request, no checks
scripts/cluster.sh argocd verify --local OLD_COMMIT
```

`argocd status` then says TEST SOURCE, and nothing from `main` is deployed. When GitHub works again, merge the revert as above and run
`scripts/cluster.sh argocd install`, which returns to `main`. In that order: the other way round brings the bad release back.
If the bad release waits for a missing image, run `argocd unblock` first. Tried on 2026-12-29 while customers ordered: 31 s until `verify`
was clean, and 33 s for the way back to the newer commit. The change from `main` to a local
commit (`9906e16`) took 28.6 s and the way back to `main` 32 s with `verify`, also with customers ordering.

**Some objects stay.** If the release added a Service or a network rule of `eshop-data`, a rollback leaves it there: Argo CD has no right to delete a
Service, and it removes nothing of `eshop-data`. The older version runs all the same, but `eshop-data` stays OutOfSync and `argocd verify` ends with
`NAME in eshop: unknown to Git`. `argocd install` ends with an error too; it says that the commit runs, names these objects and the commands. Compare
the names with the release, then remove them yourself:

```bash
export KUBECONFIG=$PWD/.cluster/eshop/kubeconfig
kubectl -n eshop delete service NAME
kubectl -n eshop delete networkpolicy NAME
```

Tried on 2026-12-29 with the step from `cc270ab` back to `9906e16`, before the Watchdog and the metrics. The older version ran after 3 min 15 s, three Services
(`backend-metrics`, `worker-metrics`, `watchdog-metrics`) and five network rules (`watchdog-to-*`, `alertmanager-to-mailpit-in`) stayed, and
after they were removed `verify` was clean.

Don't use the rollback button of the web page, `kubectl rollout undo` or `helm rollback`: Git would still name the newer
version, and Argo CD returns to it.

### What happens to the data

- **The migration stays** (FR-DEV-018). The older image finds a database that is newer than itself. Its migration changes
  nothing, writes both revisions to the log and succeeds (`MIGRATION_ALLOW_NEWER_DATABASE`). Never run `alembic downgrade`:
  it would delete what the newer version has stored. When the release is repaired, its migration has nothing left to do.
- **Orders placed in between stay**, with their payment and stock. An order is one database transaction, so it exists
  completely or not at all. A customer whose answer got lost can send the form again: the same key gives the same order.
- **Values that only the newer version knows** (a new status, a new kind of job) are the exception. The older version cannot
  read them, so a release must not write them before the version that reads them is the one to go back to. A job of a kind
  that the older worker does not know fails for good; repeat it in the back office (Jobs) after the repaired release.
- **Customers are signed out** if the release also changed Redis, because sessions live only there. Carts and orders stay.
- **Mails and imports** wait in the database while the worker restarts. A mail is sent once; only if the worker ends in the
  moment between sending and writing that down is it sent twice.

### Rehearse it

They need a cluster that is not in use, and commit nothing to this repository. One cluster is enough, in this order: `failures` refuses
to run beside the shop, and `rollback` runs without the monitoring.

```bash
scripts/cluster.sh up && scripts/cluster.sh images
scripts/cluster.sh rehearse failures                         # in a throwaway copy with its own monitoring, removed at the end
scripts/cluster.sh images NEW_TAG
scripts/cluster.sh deploy --local OLD
export KUBECONFIG=$PWD/.cluster/eshop/kubeconfig
kubectl -n eshop exec deployment/backend -- python -m app.seed demo    # products to order; a new shop has none
scripts/cluster.sh rehearse rollback --old OLD --new NEW     # a real release with a migration, and back
scripts/cluster.sh images CURRENT_TAG
scripts/cluster.sh argocd install --local CURRENT            # a commit whose images have the metrics
scripts/cluster.sh monitoring up
scripts/cluster.sh secrets                                   # OLD is from before the Watchdog: its account, see below
scripts/cluster.sh rehearse bad-releases --old CURRENT       # missing image, failed migration, worker that does not start
scripts/cluster.sh rehearse github-down --old OTHER --current CURRENT  # the way without GitHub, and back
```

`OTHER` needs other images and the same Services as `CURRENT`: objects that stay count as a failure there. Run on 2026-12-29: 31.3 s, and 34.0 s back.

**The Watchdog's account.** PostgreSQL makes it only together with a new database. A database from before the Watchdog doesn't have it. The Watchdog
then reports the database as failed, `DependencyDown` fires without end although the shop works, and it silences other alerts, `MigrationFailed`
among them. `argocd verify` names it, and this repairs it, as often as you like:

```bash
scripts/cluster.sh secrets
```

It creates the account with the files that a new database uses (`deployment/docker/postgres/sql/watchdog_*.sql`), sets its password, limits and settings, and
grants the columns of migration `0028` if that has already run. Nothing else in the database changes. An account with more than that (a membership, an owned
object, a further right) is refused by name. Best run it before the update that brings the Watchdog.
`deploy` includes it; Argo CD can't do it, because it has no right to run anything in a pod.

**What stays.** `failures` works in a throwaway copy and removes it. `rollback` and `bad-releases` order in the shop itself: their customers
(`...@example.test`), orders, payments, stock movements and mails stay in its database. For a clean shop delete the cluster (`scripts/cluster.sh down`).

**Stopping one.** Ctrl+C, `kill` and a closed terminal end the rehearsal, and it still puts everything back; that takes some minutes and can't be interrupted.
After `kill -9` or a crash of the computer nothing is put back:

```bash
scripts/cluster.sh proofs down                               # after `failures`: the throwaway copy
scripts/cluster.sh monitoring down                           # after `failures`: its monitoring
scripts/cluster.sh argocd install --local OLD                # after `rollback` and `bad-releases`: the version from before
scripts/cluster.sh argocd unblock                            # only if it hangs on the release without its image
scripts/cluster.sh argocd verify --local OLD
```

The result files `.cluster/eshop/rehearsal-*.json` also hold the time and path of every answer other than 200, 201 and 202. After each
rollback every object is compared with Git, as `argocd verify` does. If you repeat a sync by hand meanwhile, it needs the same source:
`scripts/cluster.sh argocd sync eshop-app --local REF`; and only for the commit that Argo CD follows at that moment.

`rollback` runs between the commits `15daf9c` and `9906e16`, and without the monitoring: no other pair has different images and
a migration between them (`0026` to `0028`), and their charts don't have the Services for metrics, so the alerts about the
application would be false. `bad-releases` and `failures` run with the monitoring.

Customers order the whole time through the published port. Afterwards each order, payment, stock movement and mail is
compared with what they were told. `scripts/cluster.sh rehearse failures` does the same while parts of a throwaway copy of the
shop are missing; it needs the monitoring (SHOP-089).

**Failures, run on 2026-12-28 and 29** (images `333729abf190`; three customers who order about every 6 s). Every failure begins with a hard
stop (SIGKILL) while orders are open, except the last three. No order was lost or paid twice, and no row of an import doubled.
Of mails only the number was compared then, and it was right: one lost and one doubled mail would not have been noticed. The rehearsal now compares each mail by its text; "worker stopped" and "database stopped" were repeated with it (152 and 2 mails, each once). Two cases still pass: a request of a customer that is stored twice, if another request of the same customer
got no clear answer; and a second copy that arrives only after the comparison.

| Failure | Customers get | Alert after | They order again after |
|---|---|---|---|
| API stopped | 502 | 86 s | 6 s |
| Storefront stopped | No answer | 188 s | 10 s |
| Redis stopped | 503; signed out afterwards | 76 s | 8 s |
| Database stopped | 503 | 91 s | 5 s |
| Worker stopped during an import of 5,000 rows, with 150 mails waiting | A working shop | 76 s | Never stopped; import and mails complete 19 s after its return |
| Import fails for good | A working shop | 61 s | Never stopped; complete 24 s after staff repeated it |
| Assistant broken | A working shop | 163 s | Never stopped |
| Monitoring stopped | A working shop | `monitoring status` reports it | Never stopped |

The times to the alert count from the start of the failure, the others from the end of its cause. "Never stopped": orders succeeded meanwhile; the longest gap between two orders was not measured. It took five runs: the first ones also
found mistakes in the proof and the limit of the import check ([DEVELOPMENT.md](DEVELOPMENT.md), "Known limit").

**Rollbacks, run on 2026-12-29** while three customers ordered. No order was lost or paid twice, the number of mails was right, and every object had the older content again.

| Rolled back | Alert after | Older version runs after | Longest time without an order |
|---|---|---|---|
| Healthy release with a migration (`15daf9c`, `9906e16`) | Without the monitoring | 25.5 s | 12.6 s; customers had to sign in again |
| Release without its image, with `argocd unblock` | 139 to 150 s | 9.5 and 12.7 s | 12.6 s |
| Release with a worker that does not start | 92 s | 26.1 and 26.3 s | 12.6 s |
| Migration that fails before it changes anything | 135 to 155 s | 14.2, 63.6 and 78.2 s | 12.6 s |

The bad releases ran twice, the failed migration three times. The 63.6 and 78.2 s: the failed sync was still running when the revert came, and Argo CD reads a revert only after it; in the other run (14.2 s) it had
ended before (concluded from the order of the messages, not measured by itself). A migration that fails halfway was not tried. The first time the mail about `MigrationFailed` was missing, because the Watchdog had no account in the older database
(above); after it was created by hand every alert brought its mail. The command that does it now ran
the same day: `verify` named the missing account, `secrets` repaired it, and the false alert ended after 410 and 429 s.

## 6. Testing a change before the merge

The committed files always name `main`. For a test, the script changes the source while it applies them:

```bash
scripts/cluster.sh deploy --revision feat/SHOP-087-argocd   # a pushed branch
scripts/cluster.sh deploy --local HEAD                       # a commit of this computer, nothing is pushed
scripts/cluster.sh argocd verify --local HEAD
scripts/cluster.sh argocd install                            # back to main
```

`--local` starts a small Git server in the cluster and copies the commit into it. Only Argo CD can reach it, it accepts no
pushes, and it disappears with the next `install` without `--local`. Repeat `argocd install --local REF` for every new commit.
While a test source is used, `status` says so and `verify` without the same option fails. For images of an unmerged commit:
`argocd promote COMMIT --allow-unmerged`. The Applications and the project come from the checkout, not from the branch.

**Proving the limits** (about 6 minutes). After `deploy --local HEAD`:

```bash
scripts/cluster.sh argocd proofs --local HEAD
```

It asks Kubernetes for every right of Argo CD and tries forbidden changes, directly and through throwaway Applications: Services
and policies that are not approved, another namespace, a Secret, roles, another repository. Then it watches forbidden connections,
also to PostgreSQL and Redis, during a sync with a changed Service, the repair of manual changes, and a rollback. It checks that
the published ports are bound to 127.0.0.1. While it runs, the rules allow one more connection, between pods that don't exist. It works with commits in a throwaway copy, and ends with the given commit deployed again.
What it accepts and why: [SECURITY.md](SECURITY.md) section 16.1.

## 7. Never do this

- Never put a Secret, password or token into Git or into chart values.
- Never merge a tag before `argocd check` passes, and never edit the tag by hand.
- Never run `scripts/cluster.sh proofs` beside the application. It refuses, and deleting the application by hand doesn't help
  while Argo CD restores it: DEVELOPMENT 7.4, "Before the proofs".
- Never use `kubectl apply`, `kubectl edit` or `helm upgrade` on the application while Argo CD runs. It is undone, or it
  hides a difference.
- Never delete an Application in a way that also deletes its objects (a finalizer, or "foreground" in other tools).
- Never open the web page to other computers, turn on anonymous access or create an API token.
- Never widen the project, the rights in `deployment/argocd/install/access*.yaml`, `deployment/kubernetes/admission.yaml` or the network rules just to make a sync pass.
  A new kind of object is a reviewed change in all of these places; `tests/argocd` compares them.

## 8. Updating Argo CD

Change version, commit, checksum and digest in `deployment/kubernetes/versions.env` and the image tag in
`deployment/argocd/local-source.yaml`, then run `scripts/check_argocd.sh`. In the cluster: `images`, `argocd uninstall`,
`argocd install`. The application keeps running meanwhile. Read the upgrade notes and the security advisories of Argo CD first.
