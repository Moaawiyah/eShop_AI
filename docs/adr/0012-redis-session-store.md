# ADR-0012: Redis Session Store and Rate-Limit Counters

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-05 |
| Deciders | Project owner |
| Jira | SHOP-030 |

## Context

ADR-0004 fixes server-side, cookie-identified sessions with CSRF protection
but leaves the store open (PRD UD-08: Redis or PostgreSQL). M3 needs the
store for customer sign-in (FR-AUTH-001 to 008), guest carts and CSRF tokens
(FR-AUTH-003), and the inbound rate limits of SHOP-033 (FR-AUTH-006,
NFR-SEC-015), which must hold across several application instances. Session
records are small, read on almost every request, expire on their own and are
not business records. Redis is already in the approved stack (CLAUDE.md
section 4) for rate limits, caching and queues.

## Decision

**UD-08:** sessions are stored in **Redis**, which also holds the inbound
rate-limit counters. PostgreSQL remains the only system of record; Redis
holds ephemeral state only.

- **Cookie and identifier:** the cookie carries an opaque token of 256 bits
  from `secrets`. Redis stores the record under
  `eshop:session:<SHA-256 of the token>`, so a Redis dump or log never
  contains a usable token. Cookie attributes follow ADR-0004 and SECURITY
  section 6 (`HttpOnly`, `SameSite=Lax`, `Path=/`, no `Domain`; `Secure` and
  the `__Host-` prefix in TLS environments).
- **Record:** user ID (empty for a guest), role, CSRF token, created at,
  last seen at, absolute expiry. Guest sessions exist so that guests have a
  CSRF token and a cart; they are created by `GET /api/v1/auth/csrf`.
- **Timeouts (FR-AUTH-005):** the Redis TTL is the smaller of the idle
  timeout and the time left until the absolute expiry, refreshed on use.
  Expired records disappear without a clean-up job. Defaults: customers
  30 minutes idle and 7 days absolute; back-office roles 15 minutes and
  8 hours (SHOP-006), all configurable.
- **Rotation and revocation:** sign-in and any privilege change issue a new
  token and delete the old record (FR-AUTH-004). Sign-out deletes the record.
  A per-user set (`eshop:user-sessions:<user ID>`) lists a user's sessions,
  so that a password change can revoke all of them (FR-AUTH-008).
- **Rate limits:** counters live under `eshop:rl:`, so every application
  instance enforces the same limits (SHOP-033).
- **Access control:** the default Redis user is disabled. The application
  user may only use keys under `eshop:` and may not run administrative or
  dangerous commands (`deployment/docker/redis/start-redis.sh`). Redis is
  published on 127.0.0.1 only and persists nothing.
- **Failure behaviour (ARCHITECTURE 12.5):** Redis is a non-critical
  readiness check. Without Redis, catalog reads continue; requests that need
  a session or a fail-closed rate limit return a safe 503 problem with
  `Retry-After`. Restarting Redis signs everyone out; carts survive because
  customer carts are stored in PostgreSQL.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| PostgreSQL `sessions` table | A write on most requests to refresh idle timeouts, plus a clean-up job for expired rows; rate limits would still need shared counters |
| Signed cookie sessions (no server state) | Cannot revoke sessions on sign-out or password change without server state (ADR-0004) |
| Valkey (BSD-licensed Redis fork) | Protocol-compatible drop-in; Redis is the technology named in the approved stack. Revisit if licensing matters for a deployment |
| Redis with persistence (AOF) | Sessions are cheap to recreate; persistence adds a volume and backup duties for no business value |

## Consequences

**Positive**

- Constant-time session lookups with automatic expiry and no clean-up job.
- One shared store for sessions and rate limits across instances.
- Session tokens are never stored in plain text.

**Negative**

- A new runtime dependency in Compose, CI and later in the cloud
  (a managed Redis or a container; cost evaluated before M10).
- A Redis restart signs all users out (accepted for a demo platform).
- Sign-in and other session-dependent actions are unavailable while Redis
  is down.

## Related Requirements and Tasks

- Requirements: FR-AUTH-001 to 008, NFR-SEC-003, NFR-SEC-004, NFR-SEC-015
- Tasks: SHOP-030, SHOP-031, SHOP-032, SHOP-033
- Documents: ADR-0004; `docs/ARCHITECTURE.md` sections 5 and 12.5;
  `docs/SECURITY.md` sections 6 and 9

## Reconsideration Conditions

- Sessions must survive Redis restarts (for example, long-lived sessions
  become a product requirement).
- The cloud cost of a managed Redis outweighs its value, in which case the
  PostgreSQL store is reconsidered for sessions.
