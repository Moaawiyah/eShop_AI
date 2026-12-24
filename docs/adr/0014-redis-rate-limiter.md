# ADR-0014: Redis Rate Limiter for Inbound Limits

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-05 |
| Deciders | Project owner |
| Jira | SHOP-033 |

## Context

SECURITY section 9 and FR-AUTH-006 / NFR-SEC-015 require inbound limits that
every application instance enforces together: sign-in (5 per minute per
account and per client address, with progressive back-off), registration
(10 per hour per address) and search (60 per minute per address). ADR-0012
puts the counters in Redis under `eshop:rl:`; the Redis ACL only allows keys
under `eshop:`. `.claude/rules/integrations.md` prefers maintained libraries
over custom components and asks for an ADR when a custom component is chosen.

A pure per-account lockout with escalation would let an attacker lock the
real user out by failing sign-ins against their email (account lockout
denial of service). Rate limits also depend on a trustworthy client address,
which sits behind the frontend proxy (ARCHITECTURE section 6.5).

## Decision

Use a **small Lua fixed-window limiter on the existing `RedisStore`**
(`backend/app/platform/rate_limit.py`, about 60 lines) instead of the `limits`
library.

- **Key scheme:** `eshop:rl:<scope>:<first 32 hex of SHA-256(identifier)>:<count|lock|strikes>`.
  Identifiers (emails, addresses) are hashed, so Redis holds no raw personal
  data. One atomic script per attempt (INCR, EXPIRE, limit check, lockout), so
  there is no race and one round trip.
- **Plain window** (account, registration, search): the attempt that exceeds the
  limit is refused until the window ends and is not counted; the wait never grows.
- **Progressive back-off** (client address; address and account pair): the first
  violation locks the key for one window; each repeated violation doubles the lockout
  (60 s, 120 s, 240 s, ...) up to `RATE_LIMIT_BACKOFF_MAX_SECONDS` (900 s). Locked
  attempts are refused without being counted; strikes decay after twice the cap.
- **Sign-in counts failures only:** each attempt is charged up front (atomic) and
  refunded after a successful sign-in, so a legitimate user, or users behind one
  shared address, never escalate a lockout by signing in correctly.
- **Bounded account lockout:** the per-account limits are plain fixed windows
  of failed attempts, 5 per minute (the 6th failed attempt within a minute is
  refused, AC-003) and 30 per hour. They never escalate, so an attacker can deny
  the real user for at most an hour, while guessing spread over many addresses
  is capped at about 720 attempts a day per account.
  Escalation is keyed on the (address, account) pair and on the address alone,
  so an attacker's own address is slowed down, not the victim's account.
- **Refused attempts are not charged to the account** (amendment 2026-12-24, audit finding
  secapp-02): the address and pair rules are checked first; the account windows are then checked
  and charged together in one script, all or none. A plain window never counts a refused hit, so
  nothing has to be given back later (a later refund could fall into the next window). Before
  this, about 31 quick attempts from one address used up the hourly account cap. Password reset
  requests and MFA verification use the same helper (`charge_client_then_account`). The per-user
  MFA rule has back-off, so a refusal by its own limit still sets its lockout and strike.
  Successful sign-ins are refunded, so sessions are bounded instead by a cap per account
  (`SESSION_MAX_PER_USER`, the oldest end first).
- **Failure behaviour (ARCHITECTURE 12.5):** a Redis error propagates; sign-in,
  registration and password change fail closed with the central 503. Search catches
  it, logs a warning and lets the request through (fail open).
- **Responses and events:** `429` problem `rate_limited` with `Retry-After`; a
  `rate_limited` security event with the scope and wait, never the identifier.
- **Client address:** Uvicorn applies `X-Forwarded-For` only from peers in
  `FORWARDED_ALLOW_IPS` and takes the rightmost untrusted entry. The frontend server
  first reduces the header to one resolved address (`TRUSTED_PROXY_ADDRESSES`, T-19).

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| `limits` library (MIT) | It supports a custom `key_prefix`, so the ACL is not the obstacle. It opens its own Redis connection from a URI that would embed the Redis credentials (a second client and secret handling next to `RedisStore`), and has no progressive lockout or refund semantics, which the sign-in rule needs; that logic would be custom anyway |
| `slowapi` / `fastapi-limiter` | Same gaps; they tie limits to decorators and their own storage setup |
| Rate limiting at the reverse proxy or CDN only | Account-level and back-off rules need application knowledge; no proxy exists locally. Edge limits may complement this later |
| Escalating per-account lockout | Lets an attacker lock a real user out (denial of service) |
| Sliding-window or token-bucket counters | More Redis state for no benefit at these limits |

## Consequences

**Positive**

- Every instance shares the limits; no new dependency or connection.
- One sign-in lockout lasts at most one hour, and per-address back-off still slows password
  guessing and account enumeration. It can be repeated: one address staying within 5 attempts a
  minute uses up the hourly cap in 5.1 minutes, then about 54 minutes are refused (T-20). The
  same residual holds for password reset (5 allowed requests naming the victim block the owner's
  own request for an hour) and MFA (somebody with the password can keep the owner's second
  factor refused, with a lockout escalating to 900 s).
- New anonymous sessions and guest cart writes are limited per client network with the same
  limiter (`RATE_LIMIT_GUEST_SESSION_PER_MINUTE`, `RATE_LIMIT_GUEST_CART_WRITE_PER_MINUTE`;
  amendment 2026-12-24, secapp-01 and secapp-10).
- Password changes have their own escalating rule per user (only the session
  holder can trigger it).
- Small, fully tested component (three Lua scripts).

**Negative**

- Custom code to maintain (the exception to the integration rules, recorded here).
- Fixed windows allow a burst of up to twice the limit across a window boundary.
- Redis restarts reset all counters (no persistence, ADR-0012).
- Users behind one shared address (NAT) share the per-address limits.
- **X-Forwarded-For spoofing.** Next.js sets `x-forwarded-for` from the socket
  only when the header is absent (`x-forwarded-for ??= socket.remoteAddress` in
  `next/dist/server/base-server.js`), and a route handler cannot see the socket. A client
  that reaches the frontend directly can therefore send its own chain and pick the
  address the backend sees, evading the per-address limits (never the per-account
  limit, which does not use the address). This is not fixed in Next.js. Instead:
  (a) locally the frontend binds to 127.0.0.1, so only the developer can spoof;
  (b) shared environments MUST put an edge proxy (CDN or load balancer) in front of
  the frontend that appends the real client address: the backend then takes the
  rightmost entry not belonging to a trusted proxy, which is the one the edge
  proxy added (tested with the chain `spoofed, real`); (c) per-account limits are
  unaffected either way.

## Related Requirements and Tasks

- Requirements: FR-AUTH-006, FR-AUTH-007, NFR-SEC-015, NFR-SEC-019, AC-003
- Tasks: SHOP-033; consolidated by SHOP-054
- Documents: ADR-0012; `docs/SECURITY.md` sections 9 and 4 (T-19, T-20);
  `docs/ARCHITECTURE.md` section 12.5

## Reconsideration Conditions

- The Gatekeeper (SHOP-054) consolidates inbound, outbound and AI budget limits:
  fold this limiter into it, or replace it if Gatekeeper adopts a library.
- Fixed-window bursts matter (for example a load test shows abuse at window
  boundaries): move to a sliding window.
- An edge proxy or WAF takes over per-address limits.
- A second Redis client is introduced anyway, which removes the connection argument against `limits`.
