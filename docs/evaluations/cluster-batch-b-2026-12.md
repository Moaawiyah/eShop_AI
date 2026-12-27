# Helm Charts and Secrets in the Local Cluster: Batch B Evaluation (SHOP-086, SHOP-092)

Measured on 2026-12-27 on the same computer as [Batch A](cluster-batch-a-2026-12.md): Apple M3, Docker Desktop with 8 GB (7,934 MiB
usable), about 30 containers of other stacks running. Images were built from commit `e8bb6c0`, which contains pull request #194. Guide: `docs/DEVELOPMENT.md` section 7.4.

A first run on 2026-12-26 without #194 (commit `d61e0fd`) passed 190 of 190 checks. All numbers below are from the second one unless they say otherwise.

Repeat it with `scripts/cluster.sh up`, `images`, `proofs`, `proofs --operations`, `proofs --outages` and `proofs --lifecycle`. The proofs install the real
charts with the real Secrets script in the namespace `eshop-proofs`. The copies of the manifests that Batch A used are gone.

## Result

**232 of 232 checks passed:** 128 for the installed charts, 57 for operations, 38 for outages, 9 for creating and deleting clusters.
In the first run the guide was also followed word for word in the namespace `eshop`; the smoke test passed there (8 steps).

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
| Update | `helm upgrade` to another image tag with 8 visitors: 1,167 requests, all answered, the slowest in 0.4 s. **One update is too few to judge:** see [Requests lost during updates](#requests-lost-during-updates) |
| Data | 546 products after deleting the PostgreSQL pod and after uninstalling and installing `eshop-app` |
| Secrets | Each pod holds only its own. 0 of 28 known values (among them the password, MFA secret and session token of an administrator) in logs, pod definitions, ConfigMaps or events |

## Rotation

The script was killed right after it had stored the first Secret, checked to have left the Secrets different, and was then repeated.

| Group | Complete | Killed and repeated | Interruption for 8 visitors |
|---|---|---|---|
| `postgres` | Old password refused, new one works, 8 s | The same, 8 s | 13 to 48 of 480 to 570 requests answered 503 (four runs) |
| `redis` | The same, 8 s | The same, 9 s | Catalog pages: 0 to 9 of about 430. Everything that needs a session: 503 for about 10 s |
| `keys` | Staff still sign in with their second factor | See below | None seen |

**Mail across `keys`:** with the worker stopped, 3 reset mails were queued before the rotation, 3 after it had been killed and the
backend restarted, and 3 after it was repeated. All 9 arrived in Mailpit. 3 more, sent while the keys changed with a running worker, arrived too.

## Recovery

| Situation | Result |
|---|---|
| Update with an image that doesn't exist | Reported as failed. Storefront and backend keep running, and a restarted old pod keeps its own settings. **The worker is down until the next good update**, because its old pod stops first |
| The same with `--rollback-on-failure --timeout 60s` | Reported as failed after 68 s; by then Helm had gone back and the worker ran again |
| Update whose backend never reaches a database | The new pod gets no visitors; the old one keeps serving |
| `eshop-app` uninstalled | The `migrate` Job and both volumes stay. Installing again finds everything; the storefront port opens about 1 s after Helm has finished |
| `backend-secrets` lost | The script refuses and names `--rotate keys`, which repairs it |
| All Secrets lost | The script refuses and names `--rotate all`, which repairs it. Sessions work again after about 6 s |
| Old MFA secrets after a lost key | Unreadable: 503 for that account. A new administrator can be created and enrolls normally |
| First start of PostgreSQL interrupted before the roles exist | The migration fails with "password authentication failed" for `eshop_migrator`. The documented steps repair it |

## Migrations and outages

| Situation | Result |
|---|---|
| The migration of an update fails (its table already exists) | The update is reported as failed, the Job's log names the reason, and the database is unchanged. The same three pods keep running, the worker too |
| Two migrations at once | Both wait for the lock (a third session held it for 20 s). Both succeed, one of them changes the database |
| Older image on a newer database | The Job logs "Database is at revision 0027, newer than this image (0026); nothing was changed" and succeeds. The older version runs |
| Database away for 331 s | 33 requests through the storefront: all 503, the slowest in 5.0 s. 0 restarts of worker, backend and frontend. Products back 3 to 4 s after PostgreSQL was started again, the worker ready after 8 to 17 s (two runs) |
| Database silent for 25 s (all its processes paused) | 10 requests: all 503, the slowest in 6.0 s. Nothing restarted; products and worker back in 2 s |
| Worker process paused | Restarted by its liveness check after 135 to 141 s (three runs): 60 s until its sign of life is too old, three checks, and 40 s in which it could have stopped by itself |

After each outage, sign-in worked and the worker sent a new mail. The two migrations at once were pods with the exact
specification of the real Job. The paused worker shows a blocked process; one blocked loop alone is covered by the backend's tests, not here.

## Requests lost during updates

The old backend waits 5 s before it stops, and then closes the connections that the frontend keeps open. A request that uses
such a connection in the same moment gets no answer, and the visitor saw a 502.

| Frontend | Backend replacements | Requests by 8 visitors | 502 |
|---|---:|---:|---:|
| Without the repeat, own runs | 2 | 2,330 (one phase with 40 visitors) | 0 |
| Without the repeat, independent check of commit `0c0ecb8` | 1 | 1,037 | 1 |
| Without the repeat, independent check, replaced on purpose | 12 | 9,007 | 2 |
| With one repeat of GET and HEAD | 21 | **not measured yet** | |

So about 1 of 3,000 to 4,000 requests failed. The frontend now repeats a GET or HEAD once. It doesn't repeat a POST, which
could take effect twice: **a POST can still answer 502 in that moment**, and how often was not measured, because these
visitors only read. The proof now replaces the backend 21 times under load instead of once: at the old rate (3 in 13 to 15
replacements) it would miss the fault in about 1 of 50 runs.

## Memory and database connections

Mean (peak). "Other" is all of Docker minus the cluster.

| Phase | Cluster, MiB | Other, MiB | All of Docker, MiB | CPU, cores | Connections |
|---|---:|---:|---:|---:|---:|
| Before installing | 1,395 (1,400) | 2,511 (2,524) | 3,906 (3,924) | 0.21 (0.68) | |
| Idle | 1,879 (1,884) | 2,482 (2,537) | 4,360 (4,414) | 0.18 (0.27) | 9 (9) |
| 8 visitors, 74 requests/s | 2,003 (2,042) | 2,509 (2,540) | 4,512 (4,569) | 2.25 (2.45) | 9 (9) |
| The same during an update | 1,976 (2,109) | 2,585 (2,699) | 4,561 (4,739) | 2.69 (4.71) | 10 (15) |
| 40 visitors during an update | 1,901 (2,128) | 2,639 (2,688) | 4,539 (4,724) | 2.81 (4.75) | 10 (14) |

- The highest value is 4,739 MiB of the 6,347 MiB budget (80%). No process was killed for lack of memory. Limits add up to 2,464 MiB, requests to 832 MiB.
- The cluster had already run other proofs, so "before installing" is higher than for a new one (about 750 MiB in Batch A).
- The highest number of connections was 15 in these runs and 11 in the independent check, of 33 that the settings allow and 100 that
  PostgreSQL offers. Both are right for their run: the count is taken twice a second, and a process opens connections only when
  requests overlap, so the peak depends on what the old and new pod do in the seconds they run together. The frontend
  keeps many of these pages in its cache, so this load does not push the database to its limit. The bound of 33 comes from the settings: 11 per API process, 10 per worker, 1 per migration run.

## Found on the way

- **A long database outage gave visitors a 502 after 10 s instead of a quick 503.** The backend's readiness check took its only
  pod out of the Service, and connections to a Service without pods are dropped. The backend now needs the database only to
  start and then stays in the Service. The outage was repeated with the change; it needs a review.
- `secrets --rotate all` is new; without it, losing all Secrets needed two commands, each of which refused because of the other.
- After a new Redis password the old backend pod still gets some requests for about 5 s while it stops. Accepted for a rotation by hand.
- The proofs were wrong five times and were corrected: pods that were still stopping were counted as running, a port that the
  Mailpit Service doesn't have, a session token that was not counted, old
  passwords that PostgreSQL still shows in its environment after a rotation, and a storefront port that was asked too early.

## Still open

- A backend that starts during a database outage gets no visitors until the database is back, so visitors then do get the 502 after 10 s.
- Mailpit v1.35.1 has 3 high findings with a fix: CVE-2026-124747 in three busybox packages of its Alpine base (`wget` with FTP).
  It is the newest release (checked on 2026-12-27), so there is nothing to move to yet. PostgreSQL has 2 critical and 30 high (see
  Batch A). They are reported, not gated.
- Policies don't bind the node itself. HTTPS, several nodes and other computers are not shown.
