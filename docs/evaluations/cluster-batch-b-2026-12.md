# Helm Charts and Secrets in the Local Cluster: Batch B Evaluation (SHOP-086, SHOP-092)

Measured on 2026-12-27 and 28 on the same computer as [Batch A](cluster-batch-a-2026-12.md): Apple M3, Docker Desktop with 8 GB (7,934 MiB
usable), about 30 containers of other stacks running. Images were built from the commits named under "Result". Guide: `docs/DEVELOPMENT.md` section 7.4.

A first run on 2026-12-26 without #194 (commit `d61e0fd`) passed 190 of 190 checks. A second run on 2026-12-27 (commit `e8bb6c0`) passed 232 of 232. The numbers below are from the runs of 2026-12-28 or, where several runs are named, from all of them.

Repeat it with `scripts/cluster.sh up`, `images`, `proofs`, `proofs --operations`, `proofs --outages` and `proofs --lifecycle`. The proofs install the real
charts with the real Secrets script in the namespace `eshop-proofs`. The copies of the manifests that Batch A used are gone.

## Result

| Part | Last run | Checks passed |
|---|---|---:|
| Installed charts | `62cc808`, and an independent check of `963ae88` (same code) | 148 of 148, both times |
| Operations | `62cc808` | 69 of 69 |
| Creating and deleting clusters | Independent check of `963ae88` | 9 of 9 |
| Outages | Independent check of `963ae88` | **36 of 39** |

**The 3 failed outage checks are a fault in the proof, not in the charts:** it repeated the newest migration and expected it to fail,
but 0028 only grants rights and can run twice. The proof now looks for the newest migration that creates a table. **It has not run in
the cluster since;** the 39 of 39 before that are from commit `adec6c7`.

**Failures before that, in commit `adec6c7`:** 128 of 129 for the installed charts, because 8 of 13,212 pages arrived without their
content while the backend was replaced 21 times, see [Requests lost during updates](#requests-lost-during-updates). A run just before
had passed 129 of 129, but its load looked only at the status. Operations first passed 67 of 68, because one check was wrong (see "Found on the way").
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
| Update | `helm upgrade` to another image tag with 8 visitors: then 20 more backend and 10 frontend replacements: every page complete, no change lost or doubled. See [Requests lost during updates](#requests-lost-during-updates) |
| Data | 546 products after deleting the PostgreSQL pod and after uninstalling and installing `eshop-app` |
| Secrets | Each pod holds only its own. 0 of 29 known values (among them the password, MFA secret and session token of an administrator) in logs, pod definitions, ConfigMaps, events or the release data of Helm |

## Rotation

The script was killed right after it had stored the first Secret, checked to have left the Secrets different, and was then repeated.

| Group | Complete | Killed and repeated | Interruption for 8 visitors |
|---|---|---|---|
| `postgres` | Old password refused, new one works, 8 s | The same, 8 s | Last run: 2 of 547 requests answered 503. The two before: 12 of 351 and 38 of 275 failed (34 answered 503, 16 were pages without their content). Earlier: 13 to 48 of 480 to 570 answered 503 (four runs) |
| `redis` | The same, 8 s | The same, 9 s | Catalog pages: 0 to 9 of about 430. Everything that needs a session: 503 for about 10 s. Interrupted after the last Secret, `secrets` refuses and names `--rotate redis` |
| `keys` | Staff still sign in with their second factor | See below | None seen |

**Mail across `keys`:** with the worker stopped, 3 reset mails were queued before the rotation, 3 after it had been killed and the
backend restarted, and 3 after it was repeated. All 9 arrived in Mailpit. 3 more, sent while the keys changed with a running worker, arrived too.

## Recovery

| Situation | Result |
|---|---|
| Update with an image that doesn't exist | Reported as failed. Storefront and backend keep running, and a restarted old pod keeps its own settings. **The worker is down until the next good update**, because its old pod stops first |
| The same with `--rollback-on-failure --timeout 60s` | Reported as failed after 68 s; by then Helm had gone back and the worker ran again |
| Helm killed during an update | The next update is refused ("another operation is in progress"). `helm rollback eshop-app` repairs it, and the next update works |
| Update whose backend never reaches a database | The new pod gets no visitors; the old one keeps serving |
| `eshop-app` uninstalled | The `migrate` Job and both volumes stay. Installing again finds everything; the storefront port opens about 1 s after Helm has finished |
| `backend-secrets` lost | The script refuses and names `--rotate keys`, which repairs it |
| All Secrets lost | The script refuses and names `--rotate all`, which repairs it. Sessions work again after about 6 s |
| Old MFA secrets after a lost key | Unreadable: 503 for that account. A new administrator can be created and enrolls normally |
| First start of PostgreSQL interrupted before the roles exist | The migration fails with "password authentication failed" for `eshop_migrator`. The documented steps repair it |

## Migrations and outages

| Situation | Result |
|---|---|
| The migration of an update fails (its table already exists; measured with `adec6c7`) | The update is reported as failed, the Job's log names the reason, and the database is unchanged. The same three pods keep running, the worker too |
| Two migrations at once | Both wait for the lock (a third session held it for 20 s). Both succeed, one of them changes the database |
| Older image on a newer database | The Job logs "Database is at revision 0029, newer than this image (0028); nothing was changed" and succeeds. The older version runs |
| Database away for 331 s | 33 requests through the storefront: all 503, the slowest in 5.1 s. 0 restarts of worker, backend and frontend. Products back 3 to 4 s after PostgreSQL was started again, the worker ready after 8 to 17 s (three runs) |
| Database silent for 25 s (all its processes paused) | 10 requests: all 503, the slowest in 6.0 s. Nothing restarted; products and worker back in 2 s |
| Worker process paused | Restarted by its liveness check after 135 to 141 s (four runs): 60 s until its sign of life is too old, three checks, and 40 s in which it could have stopped by itself |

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
| With one repeat of GET and HEAD, first run (status only) | 21 | 14,493 | 0 |
| With the repeat, second run (content checked too) | 21 | 13,212 | 0 |
| With the repeat, search for the cause (content checked too) | 110 | 66,103 | 0 |

**No request got a 502 any more: 0 of 93,808 over 152 replacements.** The frontend's log shows that the situation did occur: it
repeated a read 561 times in these runs. Before, about 1 of 3,000 to 4,000 requests failed.

**But a page can answer 200 without its content**, because it handles a failed read itself. The first run and all runs before the
fix looked only at the status, so they could not see this. The load now also checks the content of the three pages. It found 12 of
79,315 pages incomplete:

| Page | Pages | Cause |
|---|---:|---|
| Category page showed the error page | 8 | One read got no answer for 5 s, the frontend's time limit; the others waited for the same cached read. It began about 2 s after an old backend had stopped. A time-out is not repeated. **Why there was no answer is not known:** it didn't happen again in 110 more replacements |
| Status page: "Backend unreachable" | 1 | The read failed at once. Probably the repeat met a second connection that closed in the same moment. A test outside the cluster shows that this happens (350 of 7,522 repeats, with all idle connections closed every 40 ms). Not proven for this page, because the frontend logged nothing then when a page's read failed |
| Status page: "Backend not ready" | 3 | True at that moment: the new backend's database check ran out of time while the computer was busy. No connection was lost |

### After both servers end their connections in time

In the 6 s before it stops, a server now ends each answer with `Connection: close` (commit `62cc808`). The proof's visitors keep their
connections as browsers do; before, each request opened a new one, so a loss at the storefront could not be seen. One run:

| Replaced | Replacements | Pages and product lists | Cart changes | Sign-ins and sign-outs | Lost, incomplete or doubled | Slowest page |
|---|---:|---:|---:|---:|---:|---:|
| Backend | 21 | 15,028 | 4,675 | 242 | **0** | 0.5 s |
| Frontend | 10 | 6,255 | 2,145 | 110 | **0** | 0.6 s |

**The repeat was not needed once:** the frontend logged 0 repeated and 0 failed reads, where the two full runs before had 72 and 82
repeats. So no connection was seen to break off, and the repeat hides nothing. (The logs were copied every 2 s, so the last
moments of a stopped frontend pod may be missing.) Without the cluster, the storefront lost
0 of 77,185 requests in 100 stops, before the change 395 of 359,195.

**Independent check of commit `963ae88`,** with its own load, which also opened product pages and placed orders:

| Drain file | Replacements | Requests | Failed |
|---|---:|---:|---|
| Created, as in the charts | 80 | 54,261 | **1:** a product page got no answer for 30 s. No 502 and no broken connection |
| Not created (control) | 24 | 58,835 | 183 |

Carts and orders matched the database. The control shows that this load notices the fault and that the drain file removes it.

**Not settled: requests without any answer.** The one product page above waited while backend and frontend were being replaced. It
may be the known fault M8-11 (see below) or the same as the read that got no answer in the runs before the change (1 in 131
replacements). **Neither is proven, and the cause of that read is still unknown.** It did not appear in the 31 replacements of our own
run, which are too few to rule it out. If it returns there, the proof saves the evidence listed below.

**A POST** is still never repeated, because it could take effect twice. In this run none of the 176 sign-ins, 176 sign-outs and 6,820
cart changes failed. If a connection does break off (see the gaps below), such a request can answer 502 whether or not it took effect.

How the proof judges:

- **What really happened** is compared with each answer. A trigger in the throwaway database records every cart change that is
  written; sign-ins and sign-outs are compared with the customer's list of sessions, which live in Redis. An answer "done" must
  match exactly one change, a refusal none, and after an error it may be none or one.
- **An honest "Backend not ready"** is counted separately, and only if the log of the pod that answered shows a failed check of its
  database within 2 s and the pod wasn't stopping. All three cases above meet this. Everything else stays a failure, and
  more than 1 in 1,000 requests fails too.
- **For the read without any answer:** right after a failure the proof saves the frontend's log of failed reads, the state of CoreDNS,
  the unanswered DNS and connection packets that the node remembers, and the pods and addresses behind the Service.

**Remaining gaps:** An answer that began before the backend was told to stop keeps its connection. If it ends within the last
seconds and the frontend doesn't use the connection again before the stop signal, that one can still break off. Compose creates no
drain file, so a stop there can still lose requests on kept connections. An assistant answer that needs more than 24 s after the
frontend was told to stop is cut off.

**Not covered: product pages.** `/p/<slug>` never finishes when the backend answers 500 (known fault, backlog M8-11). A visitor
would wait 30 s for it, which looks like a lost request, so the load of the proof doesn't open product pages and proves nothing about them.

## Memory and database connections

Mean (peak). "Other" is all of Docker minus the cluster.

| Phase | Cluster, MiB | Other, MiB | All of Docker, MiB | CPU, cores | Connections |
|---|---:|---:|---:|---:|---:|
| Before installing | 1,091 (1,094) | 2,437 (2,483) | 3,528 (3,572) | 0.13 (0.17) | |
| Idle | 2,023 (2,028) | 1,988 (2,017) | 4,012 (4,040) | 0.18 (0.41) | 9 (9) |
| 8 visitors, 75 requests/s | 2,151 (2,188) | 1,932 (1,975) | 4,084 (4,124) | 2.14 (2.44) | 9 (9) |
| The same and changes, 21 backend replacements | 2,161 (2,413) | 2,095 (2,235) | 4,256 (4,390) | 2.73 (5.07) | 12 (18) |
| The same and changes, 10 frontend replacements | 2,165 (2,264) | 2,058 (2,155) | 4,224 (4,318) | 2.67 (3.66) | 9 (12) |
| 40 visitors during an update | 2,227 (2,483) | 2,052 (2,139) | 4,279 (4,487) | 2.81 (4.15) | 11 (15) |

- The highest value is 4,487 MiB (4,739 in an earlier run) of the 6,347 MiB budget (80%). No process was killed for lack of memory. Limits add up to 2,464 MiB, requests to 832 MiB.
- The highest number of connections was 11 to 19, depending on the run (18 in our last one, 17 of them from the application, and 19 in the independent check; both also change carts), of 33 that the settings allow and 100 that
  PostgreSQL offers. The count is taken twice a second, and a process opens connections only when
  requests overlap, so the peak depends on what the old and new pod do in the seconds they run together. The frontend
  keeps many of these pages in its cache, so this load does not push the database to its limit. The bound of 33 comes from the settings: 11 per API process, 10 per worker, 1 per migration run.

## Found on the way

- **A long database outage gave visitors a 502 after 10 s instead of a quick 503.** The backend's readiness check took its only
  pod out of the Service, and connections to a Service without pods are dropped. The backend now needs the database only to
  start and then stays in the Service. The outage was repeated with the change; it needs a review.
- `secrets --rotate all` is new; without it, losing all Secrets needed two commands, each of which refused because of the other.
- After a new Redis password the old backend pod still gets some requests for about 5 s while it stops. Accepted for a rotation by hand.
- The proofs were wrong eight times and were corrected: pods that were still stopping were counted as running, a port that the
  Mailpit Service doesn't have, a session token that was not counted, old
  passwords that PostgreSQL still shows in its environment after a rotation, a storefront port that was asked too early, pages counted as good by their status alone, and a check after
  `helm rollback` that expected the killed revision to change its status, which Helm leaves as it is, and a
  migration that was expected to fail when repeated but only grants rights.

## Still open

- The cause of the read and of the product page that got no answer (see above).
- The outage group has to run once more with the corrected proof.
- Product pages during an update, until M8-11 is fixed.
- A backend that starts during a database outage gets no visitors until the database is back, so visitors then do get the 502 after 10 s.
- Mailpit v1.35.1 has 3 high findings with a fix: CVE-2026-124747 in three busybox packages of its Alpine base (`wget` with FTP).
  It is the newest release (checked on 2026-12-27), so there is nothing to move to yet. PostgreSQL has 2 critical and 30 high (see
  Batch A). They are reported, not gated.
- Policies don't bind the node itself. HTTPS, several nodes and other computers are not shown.
