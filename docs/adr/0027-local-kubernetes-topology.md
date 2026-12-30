# ADR-0027: Local Kubernetes Topology

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-19 |
| Deciders | Project owner, approved 2026-12-19 (decisions 1 to 5 and 8 of the SHOP-084 proposal) |
| Jira | SHOP-084 |
| Implementation | Complete; M8 accepted by the project owner on 2026-12-30 |

## Context

M8 runs the application on a local kind cluster (ADR-0008) with Helm, Argo CD and NetworkPolicies
(FR-DEV-011 to 013, 017 to 019, NFR-SEC-018, AC-052, AC-053). Constraints:

- Docker Desktop has 8 GB on the development computer (7.75 GB usable), and other local stacks use part of it.
- The published images are AMD64 only. ARM64 publishing waits for an Alpine fix (CVE-2026-124747, ADR-0025),
  while the development computer is ARM64.
- The backend limits sign-ins by client address and believes `X-Forwarded-For` only from its proxy. Compose
  gives the frontend a fixed address; Kubernetes doesn't.
- Kubernetes would inject variables such as `BACKEND_PORT=tcp://...` for a Service called `backend`. That is
  one of the application's own settings, so the application would not start.

## Decision

Use **one kind cluster with a single node**, created and deleted by one script with pinned versions, and
reached through **one port on `127.0.0.1`**. No ingress controller, no registry, no cloud account.

### Cluster and tools

- kind v0.33.0, Helm v4.3.3 and Kubernetes v1.36.4. Tools are pinned by checksum, images by digest, all in
  `deployment/kubernetes/versions.env`. `kubectl` may be one minor version older or newer than the cluster.
- **Docker stays at 8 GB.** 10 GB is proposed to the owner only if the measured peak of all of Docker stays above
  80% (6.2 GB), a container is killed for lack of memory, or an agreed part would have to be left out.
- The frontend is a NodePort Service with `externalTrafficPolicy: Local`, so the caller's address is kept. The
  Kubernetes API also listens on `127.0.0.1` only.

### Images

- Build for the computer's own architecture, tag with the commit, scan with the existing Trivy policy, load into
  the node. `imagePullPolicy: Never`: a missing image fails at once instead of pulling one for AMD64.
- A local image may run with the one known finding, CVE-2026-124747. Any other finding of the gate stops the load.
  *(Update 2026-12-26: Alpine has the fix, so this permission is gone. Every finding of the gate stops the load.)*
  The publishing gate and its exception list do not change, and these images are never published.

### Application environment

- `APP_ENV=development`, with the production images. Everything staging enforces is configured as well (staff MFA,
  sealing keys, log pseudonyms, rate limits, CSRF, trusted proxy). Only plain HTTP, and what follows from it,
  differs: the list is in `docs/DEVELOPMENT.md` section 7.4 and is tested in the cluster.

### Network

- Every namespace of the application starts with "deny everything" in both directions. One rule per connection:
  host to frontend; frontend to backend; backend, worker, migration and Watchdog to PostgreSQL; backend, worker and
  Watchdog to Redis; worker and Alertmanager to Mailpit; Prometheus to metrics ports; Watchdog to the metrics port of the
  backend (ADR-0028, never to its public port); backend and worker to the
  OpenTelemetry Collector; all to the cluster DNS.
- The backend trusts the **pod range** for `X-Forwarded-For`. This is safe only because the policy lets nobody but
  the frontend reach its public port. A change to that policy is a security change.

### Workloads and secrets

- Every pod: `enableServiceLinks: false`, numeric non-root user, no capabilities, read-only root, `RuntimeDefault`
  seccomp, no Kubernetes token. The namespaces enforce the `restricted` security level.
- One Secret per component, created by a script from local random values, never in Git. The frontend gets none; only
  the migration gets the migration role. Kubernetes stores them unencrypted in the node, which is acceptable for
  throwaway local values only. Cloud secrets are decided in SHOP-093 and SHOP-100.
- One replica per component. The worker is recreated instead of running twice during an update.

### Delivery (SHOP-086, SHOP-087)

- Two Helm charts: `eshop-data` (PostgreSQL, Redis, Mailpit) and `eshop-app` (migration, backend, worker, frontend,
  policies). In one chart, a migration hook would wait forever for a database that is installed after it.
- Argo CD v3.6.7 follows `main`. The image tag is a value in Git, so deploying and rolling back are merged pull
  requests. Argo CD cannot load images: the script does that before the tag is merged.
- One migration Job before each sync, with the migration role. If it fails, the old version keeps running. A rollback
  does not undo migrations (FR-DEV-018).

### Changes to the application

Allowed, each in its own pull request with tests: a health route in the frontend, a database lock around
migrations if two can run at once, metrics endpoints, a worker sign of life that other processes can read, and the
Watchdog process (ADR-0028). The architecture contracts stay as they are.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Several nodes | About 1 GB more per node, and imported product images would need shared storage |
| PostgreSQL and Redis outside the cluster | Saves about 0.6 GB, but policies and rollback could not be shown end to end. Fallback if memory runs out |
| minikube, k3d | Both work; kind is the project's choice since ADR-0008 |
| Docker Desktop's own Kubernetes | Its version cannot be pinned and CI cannot use it |
| Helm 3 | Security fixes end in February 2027 |
| Traefik or Envoy Gateway | 100 to 300 MB and one more proxy to trust. Reconsider when HTTPS is needed |
| ingress-nginx | Retired, no security fixes |
| Published AMD64 images with emulation | Slower, more memory, and not what runs on the computer natively |
| Publishing ARM64 with an exception | The owner decided against exceptions |
| `APP_ENV=staging` with HTTPS | Needs certificates and a proxy now; M9 and M10 need it anyway |
| A new `local-kubernetes` environment | One more code path to test without a benefit |

## Consequences

**Positive**

- The whole cluster can be created, checked and deleted with one command each, at no cost.
- Network rules, users and secrets are closer to a cloud deployment than Compose is.

**Negative**

- Secure cookies over HTTPS are not proven in M8.
- One node shows neither scheduling across nodes nor the loss of a node.
- The images in the cluster are not the published ones. They come from the same Dockerfiles and commit.
- Two local ways to run the application have to be maintained (Compose and Kubernetes).

## Related Requirements and Tasks

- Requirements: FR-DEV-011 to FR-DEV-013, FR-DEV-017 to FR-DEV-019, NFR-SEC-018, AC-052, AC-053
- Tasks: SHOP-084, SHOP-085, SHOP-086, SHOP-087, SHOP-091, SHOP-092
- Documents: ADR-0008, ADR-0025, `docs/ROADMAP.md` section 7 (M8, with the Kubernetes risk register)

## Reconsideration Conditions

- The memory rule above is met, or a second replica or node is needed.
- Alpine fixes CVE-2026-124747: publish ARM64 and deploy the published images by digest.
- HTTPS or several host names are needed locally: add a gateway.

## Amendment 2026-12-27: Argo CD may change NetworkPolicies and Services in `eshop` (SHOP-087)

Two decisions of the project owner on 2026-12-27, for M8 Batch C and the local kind cluster only. Not valid for AWS, EKS, staging or
production.

- **Decision:** Argo CD may create, change and delete NetworkPolicies in the namespace `eshop`. The Trivy finding KSV-0056 for this
  right is accepted until 2027-03-12, for the file `deployment/argocd/install/access.yaml` only.
- **Second decision:** Argo CD may also create and change Services in `eshop`, but not delete them. The same finding is accepted
  separately until 2027-03-12, for the file `deployment/argocd/install/access-services.yaml` only.
- **Condition of the second decision:** the API server itself refuses everything that is not approved. Kubernetes has this built in
  (ValidatingAdmissionPolicy, `deployment/kubernetes/admission.yaml`), so no further controller is needed. It covers Services,
  the addresses behind them and NetworkPolicies, for everybody and only in `eshop`. Argo CD has no right on these rules.
- **Reason:** the policies and Services are part of the application that Argo CD deploys. Without this right it could not restore the default
  deny after a manual change.
- **Limits:** roles in one namespace, no ClusterRole, no rights on Secrets, roles, other namespaces or cluster networking. The
  default deny and the rules for backend, PostgreSQL and Redis stay as decided above. The project allows one repository, one
  namespace and seven kinds of objects. CI compares every right and every policy exactly.
- **Alternative:** the setup script creates the policies. A merged pull request could then no longer add a connection, and manual
  changes would stay unnoticed.
- **Remaining risk, exact rights and conditions for the end:** `docs/SECURITY.md` section 16.1.
- **Price:** a new or changed Service or connection is written in two places (the chart, and the approved list in
  `scripts/chart_checks/`, from which the rules are made), and the administrator applies the rules before the merge (`docs/GITOPS.md` section 2.1).
- **Not enforceable:** the administrator can remove the rules, and the binding of the storefront port to 127.0.0.1 is a setting of
  kind that Kubernetes cannot check.

## Amendment 2026-12-28: three metrics Services (SHOP-089)

- **Decision** of the project owner on 2026-12-28, for the local kind cluster and the namespace `eshop` only: the second decision above
  also covers exactly `backend-metrics`, `worker-metrics` and `watchdog-metrics`. The expiry stays 2027-03-12.
- **Reason:** Prometheus needs a fixed name for each process without rights in Kubernetes, and the public Service of the backend must not
  offer the metrics port (ADR-0028).
- **Conditions:** ClusterIP only; own selector and port; no delete and no wildcard right; only authorized monitoring workloads connect;
  no private content and no unbounded labels in the metrics; verified in the running cluster, where Prometheus has to read all
  three. The list with enforcement and proof of each is in `docs/SECURITY.md` section 16.1.
