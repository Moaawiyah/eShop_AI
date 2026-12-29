# GitOps with Argo CD (local cluster)

> **Status (2026-12-28): run in the local cluster (SHOP-087).** First deployment, promotion, repair of manual changes, rollback, a
> failed migration, missing images, pods that don't start until "Degraded" (about 10 minutes; an object removed in the same
> commit stays until the new pods work), a silent database and a missing Git server during a sync, and uninstalling and
> installing again were tried with `--local`. Following `main` itself begins with the merge, so an outage of GitHub is not tried.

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

Revert the pull request that changed the tag, and merge the revert. Argo CD then deploys the older images.

- The older images must still be in the cluster. They are, unless the cluster was recreated since. Check on the branch
  of the revert: `scripts/cluster.sh argocd check`. If they are missing: `scripts/cluster.sh images TAG`.
- **A rollback does not undo migrations** (FR-DEV-018). The older image finds a database that is newer than itself. Its
  migration changes nothing, writes both revisions to the log and succeeds (`MIGRATION_ALLOW_NEWER_DATABASE`). This works
  only if the older code can use the newer schema, which is why schema changes are made in two steps (expand, contract).
- Do not use the rollback button of the web page. It is refused while automatic sync is on, and Git would still name the
  newer version.

The rehearsal and the full runbook are SHOP-091.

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
