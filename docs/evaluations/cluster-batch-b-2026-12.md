# Helm Charts and Secrets in the Local Cluster: Batch B Evaluation (SHOP-086, SHOP-092)

Measured on 2026-12-26 on the same computer as [Batch A](cluster-batch-a-2026-12.md): Apple M3, Docker Desktop with 8 GB (7,934 MiB
usable), about 30 containers of other stacks running. Images were built from commit `d61e0fd`. Guide: `docs/DEVELOPMENT.md` section 7.4.

**Part 1 of 2.** The points under [Still open](#still-open) need pull request #194 and are not proven yet.

Repeat it with `scripts/cluster.sh up`, `images`, `proofs`, `proofs --operations` and `proofs --lifecycle`. The proofs install the real
charts with the real Secrets script in the namespace `eshop-proofs`. The copies of the manifests that Batch A used are gone.

## Result

**190 of 190 checks passed:** 128 for the installed charts, 53 for operations, 9 for creating and deleting clusters.
The guide was also followed word for word in the namespace `eshop`; the smoke test passed there (8 steps).

| Required proof | Evidence |
|---|---|
| First install in the documented order | Secrets, `eshop-data`, `eshop-app` with 546 demo products in 19 to 21 s, with the network policies active from the start |
| `restricted` level | Every pod runs with its own numeric user, no capabilities, and a root file system that is mounted read-only. The namespace refuses a root pod |
| Network policies | Without policies all 57 tested connections work. With them, 7 are allowed and 50 refused. An upgrade restores all 18 after they were deleted |
| Way out | Port 25 of an outside server, 169.254.169.254, the Kubernetes API and a pod in another namespace: refused for backend, worker, frontend, migration and an unknown pod |
| Way in | A pod that may open any connection itself, and one in another namespace labelled `frontend`, reach none of the five services |
| Default deny | A pod that no other rule names as a receiver cannot be reached |
| Forged `X-Forwarded-For` | A pod reaches neither the backend nor the storefront. A visitor who forges a new address each time is still blocked at the sixth sign-in |
| Real visitor address | Two visitors with different addresses have separate limits, so the backend sees their addresses, not that of the node |
| Redis 8.12.2 | Starts; the application may use only `eshop:` keys; `FLUSHALL`, `CONFIG`, `KEYS`, `ACL` and access without a password are refused |
| Product images | The worker writes, the backend serves the same bytes through the storefront and cannot write. The image survives new pods and uninstalling |
| Update | `helm upgrade` to another image tag with 8 visitors: 1,070 requests, all answered, the slowest in 0.7 s |
| Data | 546 products after deleting the PostgreSQL pod and after uninstalling and installing `eshop-app` |
| Secrets | Each pod holds only its own. 0 of 28 known values (among them the password, MFA secret and session token of an administrator) in logs, pod definitions, ConfigMaps or events |

## Rotation

The script was killed right after it had stored the first Secret, checked to have left the Secrets different, and was then repeated.

| Group | Complete | Killed and repeated | Interruption for 8 visitors |
|---|---|---|---|
| `postgres` | Old password refused, new one works, 8 s | The same, 8 s | 13, 13 and 37 of about 480 requests answered 503 (three runs) |
| `redis` | The same, 8 s | The same, 9 s | Catalog pages: 0 to 9 of about 430. Everything that needs a session: 503 for about 10 s |
| `keys` | Staff still sign in with their second factor | See below | None seen |

**Mail across `keys`:** with the worker stopped, 3 reset mails were queued before the rotation, 3 after it had been killed and the
backend restarted, and 3 after it was repeated. All 9 arrived in Mailpit. 3 more, sent while the keys changed with a running worker, arrived too.

## Recovery

| Situation | Result |
|---|---|
| Update with an image that doesn't exist | Reported as failed. Storefront and backend keep running, and a restarted old pod keeps its own settings. **The worker is down until the next good update**, because its old pod stops first |
| `eshop-app` uninstalled | The `migrate` Job and both volumes stay. Installing again finds everything; the storefront port opens about 1 s after Helm has finished |
| `backend-secrets` lost | The script refuses and names `--rotate keys`, which repairs it |
| All Secrets lost | The script refuses and names `--rotate all`, which repairs it. Sessions work again after about 6 s |
| Old MFA secrets after a lost key | Unreadable: 503 for that account. A new administrator can be created and enrolls normally |
| First start of PostgreSQL interrupted before the roles exist | The migration fails with "password authentication failed" for `eshop_migrator`. The documented steps repair it |

## Memory and database connections

Mean (peak). "Other" is all of Docker minus the cluster.

| Phase | Cluster, MiB | Other, MiB | All of Docker, MiB | CPU, cores | Connections |
|---|---:|---:|---:|---:|---:|
| Before installing | 1,610 (1,613) | 2,067 (2,103) | 3,677 (3,715) | 0.13 (0.18) | |
| Idle | 2,090 (2,097) | 2,063 (2,085) | 4,153 (4,170) | 0.17 (0.34) | 6 (6) |
| 8 visitors, 61 requests/s | 2,203 (2,232) | 2,087 (2,121) | 4,290 (4,342) | 2.14 (2.40) | 7 (8) |
| The same during an update | 2,246 (2,473) | 2,178 (2,292) | 4,423 (4,599) | 2.83 (4.67) | 7 (8) |
| 40 visitors during an update | 2,085 (2,326) | 2,322 (2,468) | 4,408 (4,638) | 2.61 (3.95) | 7 (10) |

- The highest value is 4,638 MiB of the 6,347 MiB budget (80%). No process was killed for lack of memory. Limits add up to 2,464 MiB, requests to 832 MiB.
- The cluster had already run other proofs, so "before installing" is higher than for a new one (about 750 MiB in Batch A).
- The highest number of connections in any run was 12, of 33 that the settings allow and 100 that PostgreSQL offers. The frontend
  keeps many of these pages in its cache, so this load does not push the database to its limit. The bound of 33 comes from the settings.

## Found on the way

- `secrets --rotate all` is new; without it, losing all Secrets needed two commands, each of which refused because of the other.
- After a new Redis password the old backend pod still gets some requests for about 5 s while it stops. Accepted for a rotation by hand.
- The proofs were wrong four times and were corrected: a port that the Mailpit Service doesn't have, a session token that was not counted, old
  passwords that PostgreSQL still shows in its environment after a rotation, and a storefront port that was asked too early.

## Still open

- **Needs pull request #194:** a failed migration keeps the old version; two migrations at once; an older image on a newer database; the
  database away for more than 5 minutes with 0 worker restarts; a stuck worker loop is restarted. Images of this run lack `--live`, so
  the worker's liveness check still depended on the database.
- Mailpit has 3 high findings with a fix, PostgreSQL 2 critical and 30 high (see Batch A). They are reported, not gated.
- Policies don't bind the node itself. HTTPS, several nodes and other computers are not shown.
