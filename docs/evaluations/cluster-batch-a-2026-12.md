# Local Kubernetes Cluster: Batch A Evaluation (SHOP-085)

This page has two runs: 2026-12-19 (below) and the [repetition of 2026-12-26](#repetition-on-2026-12-26) with the current code.

Measured on 2026-12-19 on the development computer: Apple M3, 8 CPUs, Docker Desktop (Engine 29.9.3, ARM64) with 8 GB,
of which 7,934 MiB are usable. The owner's 17 other containers kept running. Application code: `main` at `756f900`. Decisions: [ADR-0027](../adr/0027-local-kubernetes-topology.md). Guide: `docs/DEVELOPMENT.md` section 7.4.

Repeat it with `scripts/cluster.sh up`, `images`, `proofs` and `proofs --lifecycle`. Every check is written to
`.cluster/<name>/proofs.json` or `proofs-lifecycle.json`.

## Result

**84 of 84 checks passed:** 75 with the application in the cluster, 9 for creating and deleting clusters.

| Required proof | Evidence |
|---|---|
| Reproducible, idempotent creation | Two clusters created at once from the same files are equal (node image, versions, images, pod range). A second `up` takes 1.4 s and changes nothing. A stopped cluster returns in 6 s with its data |
| NetworkPolicy enforcement | Without policies, all 29 tested connections work. With them, 8 are allowed and 21 refused, also from another namespace and to the Kubernetes API |
| ARM64 images | Built, scanned and loaded locally. All five components report `aarch64`; pull policy `Never`, 0 pulls |
| PostgreSQL without root | Runs as user 999 without capabilities and with a read-only root, starts on an empty volume, and keeps 546 products when its pod is replaced. The namespace refuses a root pod |
| Service variable collision | With injected variables the application refuses to start (`backend_port`, `postgres_port`, `redis_port`). With `enableServiceLinks: false` it starts |
| Memory budget | Peak 4,148 MiB for all of Docker; budget 6,347 MiB (80%). 0 processes killed |
| Safe cleanup | After deleting, the 94 containers, 97 volumes, 14 networks and 101 images are the same as before. Unconfirmed, foreign and other checkouts' clusters are refused |

Security in the cluster: CSRF token and origin checks, permissions, required two-factor sign-in for staff, sign-in limits
that forged addresses can't avoid, and one Secret per component (no value in 35 KiB of logs from 13 pods, pod definitions,
ConfigMaps or events). With `APP_ENV=staging` the same settings fail only for HTTP origins and cookies without `Secure`.

## Memory

| Phase | Cluster node, mean (peak) MiB | All of Docker, mean (peak) MiB |
|---|---:|---:|
| Empty cluster | 785 (789) | 3,262 (3,272) |
| Application idle | 1,577 (1,580) | 4,005 (4,043) |
| 8 visitors without pause, 85 requests/s | 1,632 (1,690) | 4,061 (4,089) |
| The same while backend, worker and frontend are replaced | 1,711 (1,960) | 3,960 (4,148) |

"All of Docker" is the memory of the whole Docker virtual machine, so it includes the other stacks and varies with them.
An earlier run on the same day peaked at 4,269 MiB. Samples are taken about once a second, so shorter peaks can be missed;
the count of killed processes covers the whole time.

| Component | Under load, MiB | Limit, MiB |
|---|---:|---:|
| Frontend | 244 | 320 |
| Backend | 183 | 512 |
| Worker | 98 | 448 |
| PostgreSQL | 50 | 512 |
| Redis | 6 | 128 |

Docker can stay at 8 GB for Batch B. About 2,200 MiB remain below the budget. The monitoring of batches D and E is
estimated at 1.2 to 1.6 GB of limits (ADR-0028), so it must be measured again there.

## Times

| Step | Seconds |
|---|---:|
| `up`, new cluster | 28 to 38 |
| `images` (build, four scans, load) | 86 |
| Application installed with 546 products | 27 |
| `proofs` | 151 |
| `proofs --lifecycle` | 47 |

## Found and fixed on the way

- **Updates lost requests.** With policies active, a new frontend pod hung for about 5 s, because the policy agent drops the
  first packets of a pod it doesn't know yet, and old pods closed too early. Now old pods serve 5 s longer and a new frontend
  gets visitors only after it has reached the backend: 1,976 requests during an update, all answered, the slowest in 0.4 s.
- **Ownership of a cluster** was recorded only at the end and did not tell checkouts apart. Now the cluster mounts its
  definition file from the checkout that created it.
- **Scanner settings** of the caller could have weakened the local scan. They are now ignored.

## Open points

- **Official database images.** They are the versions Compose already uses, and no gate covers them. Findings with a fix:
  PostgreSQL 2 critical and 30 high vulnerabilities, Redis 4 high. All but one of PostgreSQL's are in the helper `gosu`, which
  never runs in the cluster (the pod starts as user 999). The other, a critical one, is in `libxml2` (CVE-2026-6653). The scan
  also reports the example TLS key that Debian generates in the PostgreSQL image; it isn't used here, because TLS is off.
  How to treat these findings is the owner's decision.
- The ARM64 frontend image still has CVE-2026-124747 and stays unpublished (ADR-0025). (Fixed in Alpine by 2026-12-26, see below.)
- Network policies don't bind the node itself: the kubelet reaches the backend for its checks although no rule allows it.
- Not shown: HTTPS with `Secure` cookies, several nodes, and behaviour on other computers.
- These are proof manifests. The Helm charts (SHOP-086) must bring the same controls and pass the same checks. (Done: [Batch B](cluster-batch-b-2026-12.md), which removed the proof manifests.)

## Repetition on 2026-12-26

The same computer, after the M0 to M7 remediation was merged into this branch (commit `5eeb92b`). About 30 containers of other
stacks were running, and other work on the computer made the numbers vary, so they are not directly comparable with those above.

**92 of 92 checks passed:** 83 with the application in the cluster, 9 for creating and deleting clusters. An earlier
lifecycle run on this day had 8 of 9: the list of containers had changed between the two inventories. That run did not
record which one, so the cause is not proven. Two other containers restart all the time, and their state changes by itself. The
check now treats `restarting` as `running` and names every difference; the two runs after that first one passed.

### What had to change

| Point | Before | Now | Reason |
|---|---|---|---|
| Frontend memory limit | 320 MiB | 768 MiB | Compose has it since the remediation: 100 visitors need 379 MiB. Under the light load here the pod already reached 320 MiB |
| Time to stop backend and worker | 30 s | 40 s | 5 s delay, 20 s for open work, 3 s for audit entries, and a margin |
| Redis | 8.12.1 | 8.12.2 | Security release; the image scan goes from 4 high findings with a fix to none |
| `gosu` in the PostgreSQL pod | Present, unused | Covered by an empty file, cannot run | See below |
| Pin check | Compared tags | Compares tag and digest with `compose.yaml` | Compose pins digests since 2026-12-25 |

New checks: newest migration (0025), body limit of 1 MiB in frontend and backend, refused sign-ins and back-office calls in the
audit log, no right to change or empty that log, and PostgreSQL without `gosu`.

### Memory, CPU and disk

Final run, mean (peak). "Other" is all of Docker minus the cluster: the other stacks and Docker's own share.

| Phase | Cluster, MiB | Other, MiB | All of Docker, MiB | Cluster CPU, cores |
|---|---:|---:|---:|---:|
| Empty cluster | 749 (751) | 2,844 (2,862) | 3,592 (3,610) | 0.09 (0.13) |
| Application idle | 1,543 (1,554) | 2,467 (2,495) | 4,010 (4,035) | 0.20 (0.36) |
| 8 visitors without pause, 67 requests/s | 1,660 (1,711) | 2,556 (2,628) | 4,216 (4,325) | 2.26 (2.51) |
| The same during an update | 1,742 (1,998) | 2,663 (2,768) | 4,405 (4,565) | 2.35 (4.53) |

After deleting the cluster, all of Docker used 3,533 MiB; the containers of the other stacks account for 1,875 of them.
The highest value of the day was 4,788 MiB, sampled every second from creating the cluster to the end of the first lifecycle run,
image builds and two extra clusters included. The limit is 6,347 MiB (6.2 GB). No process was killed. The application's limits add up to
2,368 MiB and its requests to 736 MiB. The node uses 2.7 GB of disk, plus the images kept on the computer.

| Step | Seconds |
|---|---:|
| `up`, new cluster | 33 |
| `up` again, nothing changed | 1.4 |
| `images` | 115 |
| Application installed with 546 products | 28 to 42 |
| `proofs` | 151 to 166 |
| `proofs --lifecycle` | 55 to 58 |

During the updates 2,928 requests were all answered. The slowest took 2.8 s, close to the limit of 3 s in the check.

### Versions

Checked against the official release pages on 2026-12-26: kind v0.33.0 is the newest and lists `kindest/node:v1.36.4` with the pinned
digest; Helm v4.3.3 is the newest; all six checksums match; node, PostgreSQL and Redis images exist for ARM64 and AMD64.
Kubernetes itself is at v1.36.8, which fixes CVE-2026-78663, but kind has no newer 1.36 image. The API listens on
`127.0.0.1` only, so the pin stays until kind publishes one.

### Findings in the database images

| Image | Critical | High at the gate | What they are |
|---|---:|---:|---|
| `postgres:18.7-trixie` (pinned, newest build) | 2 | 30 | 1 and 29 in `gosu`; `libxml2` CVE-2026-6653 without a Debian fix; Debian's example TLS key |
| The same without `gosu` (test build) | 1 | 1 | `libxml2` and the example key remain |
| `postgres:18.7-alpine3.25` | 1 | 32 | 1 and 29 in `gosu`, 3 in busybox |
| The same without `gosu` and with `apk upgrade` (test build) | 0 | 0 | |
| `redis:8.12.2-trixie` (pinned) | 0 | 0 | |

- **No official fix for `gosu`.** The newest release, 1.20, is built with Go 1.24.6, and its authors do not rebuild it for
  findings in Go code that it doesn't use. Waiting for a new PostgreSQL image is therefore not a plan.
- **It never runs in the cluster.** The entrypoint calls it in one place, only when it starts as user 0. The pod starts as 999, and
  the namespace refuses root. As proof, an empty file that cannot be executed covers `gosu` in the pod: PostgreSQL still fills an
  empty volume and starts, and calling `gosu` answers "Permission denied".
- **In Compose it does run**, once at each start, because the container starts there as root.
- **Possible next step, not implemented:** a small image of our own from the Alpine variant, without `gosu`. It passes both gates without an
  exception. Costs: one more image to build, scan and update; another user number (70 instead of 999); another C library with
  other sorting rules, so existing databases need a dump and restore, and search and sorting need a new test.
