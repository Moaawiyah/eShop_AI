# Local Kubernetes Cluster: Batch A Evaluation (SHOP-085)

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
- The ARM64 frontend image still has CVE-2026-124747 and stays unpublished (ADR-0025).
- Network policies don't bind the node itself: the kubelet reaches the backend for its checks although no rule allows it.
- Not shown: HTTPS with `Secure` cookies, several nodes, and behaviour on other computers.
- These are proof manifests. The Helm charts (SHOP-086) must bring the same controls and pass the same checks.
