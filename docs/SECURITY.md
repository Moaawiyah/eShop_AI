# eShop_AI — Security

| Field | Value |
|---|---|
| Document | Security baseline and threat model |
| Version | 0.1 — Draft |
| Status | Approved by the project owner (2026-11-28, M0 exit); changes through pull requests |
| Jira | SHOP-004 |
| Milestone | Written in M0; maintained through M8 |
| Last updated | 2026-12-30 |
| Related | [PRD](PRD.md) section 13 · [Architecture](ARCHITECTURE.md) section 12 · [ADR-0004](adr/0004-cookie-sessions-and-csrf.md) · [`.claude/rules/security.md`](../.claude/rules/security.md) |

> **Implementation status (2026-12-30, M8):** the application controls of M1
> to M7 are implemented; each section and table row states its own status and
> the task behind it. For Kubernetes, the controls are proven in a local test
> cluster with Helm charts, Argo CD and monitoring (M8, section 16). AWS and the DevOps AI assistant are
> **planned**.

> **What the acceptance of M8 means for security.** The owner accepted M8 on 2026-12-30 with the documented
> limitations ([ROADMAP](ROADMAP.md), M8 acceptance record). **That is not an acceptance of every remaining security
> risk.** 148 findings and 11 verification gaps of all milestones, M0 to M7 included, stay open and postponed. The
> four exceptions keep their end dates (Pillow 2027-01-21, `gcp-service-account` 2027-02-12, both KSV-0056
> 2027-03-12), and no new one was added. Nothing in the acceptance covers AWS, staging or a public address.

Normative rules live in `CLAUDE.md` section 11 and
`.claude/rules/security.md`; requirements live in PRD section 13
(NFR-SEC). This document explains how those rules are applied, the
threat model, and the operational procedures.

## Status Legend

| Status | Meaning |
|---|---|
| **Implemented** | In place and verifiable in the repository today |
| **Planned** | Approved design; implemented in the listed task or milestone |
| **Deferred** | Depends on an unresolved decision (UD-nn) |

## 1. Security Objectives

| ID | Objective | Measure |
|---|---|---|
| SO-1 | No real payment or personal data is ever processed | Simulated payments only (FR-PAY-003); synthetic data (NFR-PRIV-001) |
| SO-2 | Customers can access only their own data | Server-side, object-level authorization on every endpoint (NFR-SEC-005) |
| SO-3 | Credentials and secrets never leave their managed store | No secrets in Git, images, logs or prompts (NFR-SEC-013, NFR-SEC-014) |
| SO-4 | AI features cannot be used to escalate privileges or leak data | Read-only, authorized tools; no personal data to LLMs (NFR-AI-002, NFR-AI-003) |
| SO-5 | Known-vulnerable dependencies and images are detected before release | Automated scanning from M1, blocking thresholds from M7 |
| SO-6 | Security incidents are detectable, traceable and recoverable | Audit events, correlation IDs, alerts, tested restores |
| SO-7 | No cloud cost or exposure without explicit approval | `CLAUDE.md` section 12; [ADR-0006](adr/0006-local-first-incremental-cloud.md) |

## 2. Implemented Controls (M0)

| Control | Evidence |
|---|---|
| Secret files ignored by Git (`.env`, `.env.*` except `.env.example`, keys, Terraform state and variables, cloud configuration) | `.gitignore`; `git check-ignore -v .env` |
| `.env.example` contains placeholders only | `.env.example` |
| Security headers, CORS and Origin verification (SHOP-019, section 8.1) | `backend/app/api/security.py`, `frontend/src/lib/security/headers.ts`; backend `tests/api/test_security.py` |
| Human approval required for commits, pushes, cloud access, paid APIs and destructive operations | `CLAUDE.md` section 12 |
| Security rules always loaded for AI-assisted work | `.claude/rules/security.md` (no `paths:` filter) |
| Documentation consistency checks, read-only | `scripts/validate_docs.py` |
| Claude Code permission rules: secret files denied for reading; force pushes, `terraform apply`/`destroy`, cloud CLIs and `sudo` denied; dependency installs, Git history changes, GitHub and Jira writes and database tools require approval; bypass mode disabled; auto-approved `python3` commands are exact validation commands only, and `git diff`, `git log` and `git show` are auto-approved only in exact read-only forms (`git blame` and other content-printing forms ask) (SHOP-007) | `.claude/settings.json` |
| Deterministic PreToolUse hooks covering forms the rules cannot express (`git -C . push -f`, `sh -c`, heredocs and stdin fed to shells, wrapper options, `$(...)`, commands behind shell keywords (`if`/`then`, `do`, `{`, `!`, function bodies), credential-shaped content, deletions outside the project); any command naming a secret file is denied unless it only handles the name. For Git this fails closed: a secret path in any argument, option value (`-L1,5:.env`) or `<rev>:<path>` object is denied, except for `status`, `check-ignore`, `check-attr`, `ls-files`, `rm` and `log` with name-only options. `git -C` outside the project, `-c`, `--git-dir`, `--work-tree`, `--stdin`/`--batch` input, and `git diff`/`git grep` on files outside the repository require approval. Matching is case-insensitive and symlinks are resolved. Known false positives: searching history for the literal text `.env` with `git log -S.env` or `-G.env` is denied (use the Grep tool for working-tree searches). Defense in depth, not a sandbox: secrets opened by a program's own code (`python3 -c "open('.env')"`), variables or globs expanded at run time, aliases and scripts run from files are not inspected, and the parser is not a full shell grammar (SHOP-007) | `.claude/hooks/`; `scripts/tests/test_claude_hooks*.py`, `scripts/tests/test_claude_git_checks.py` |

## 3. Trust Boundaries and Attack Surface

Trust boundaries TB-1 to TB-7 are defined in
[ARCHITECTURE section 12.1](ARCHITECTURE.md#121-trust-boundaries).

| Attack surface | Exposed through | Main threats | Primary controls (section) |
|---|---|---|---|
| Authentication endpoints | `/api/v1/auth/*` | Credential stuffing, enumeration, session fixation | 5, 6, 9 |
| Customer APIs | `/api/v1/me`, cart, orders | IDOR, CSRF, price tampering | 6, 7, 8 |
| Back-office APIs and UI | `/api/v1/admin/*` | Privilege escalation, mass assignment | 7, 8 |
| Search and catalog | `/api/v1/products`, `/search` | Injection, scraping, expensive queries | 8, 9 |
| File imports | CSV and JSON upload | Oversized or malicious files, formula injection, stored XSS | 8 |
| External product sources | Integration adapters | SSRF, malicious responses, quota exhaustion | 10 |
| AI assistants | `/api/v1/assistant` (the DevOps `/api/v1/ops` surface is planned for M11, not implemented) | Prompt injection, data exfiltration, cost abuse | 11, 12 |
| CI/CD | GitHub Actions | Secret leakage, poisoned dependencies or actions | 13, 14 |
| Containers and clusters | Images, Compose, kind | Vulnerable bases, root containers, exposed ports | 15 |
| Cloud account | AWS (deferred) | Over-privileged roles, public resources, cost abuse | 16 |

## 4. Threat Model

STRIDE summary per boundary; the condensed version is in
[ARCHITECTURE section 12.2](ARCHITECTURE.md#122-threat-model-summary-stride).

| ID | Threat | Boundary | Likelihood | Impact | Mitigation | Status |
|---|---|---|---|---|---|---|
| T-01 | Credential stuffing or brute force on sign-in | TB-2 | High | Medium | Rate limits with back-off, Argon2id, uniform errors | Argon2id, uniform errors and rate limits with back-off implemented (SHOP-031, SHOP-033) |
| T-02 | Session hijacking via XSS | TB-1, TB-2 | Medium | High | `HttpOnly` cookies, CSP, output encoding | CSP implemented (SHOP-019); cookies implemented (SHOP-031) |
| T-03 | Cross-site request forgery | TB-2 | Medium | High | Synchronizer token plus `Origin` check | `Origin` check implemented (SHOP-019); token implemented (SHOP-032) |
| T-04 | Insecure direct object reference | TB-2 | Medium | High | `/me` endpoints, object-level checks, authorization sweep tests | Customer endpoints implemented (SHOP-031, SHOP-036 to SHOP-038: own-data queries, `404` for foreign orders and addresses, authorization sweep test that classifies every API operation); back-office RBAC implemented (SHOP-040): `require_permission` re-reads roles per request, admin route sweep (AC-019) |
| T-05 | Client-side price or total tampering | TB-2 | Medium | Medium | Server-side totals in cents (FR-CART-004) | Cart implemented (SHOP-036: prices never accepted from clients, totals recomputed from catalog prices); checkout implemented (SHOP-037: the order total is recomputed from catalog prices and must equal the total the customer confirmed; `409 cart_changed` otherwise) |
| T-06 | Overselling through concurrent checkouts | TB-3 | Medium | Medium | Single-transaction stock decrement with rows locked `FOR UPDATE` in ascending product order (FR-CHK-007) | Implemented, SHOP-037 (AC-015: 50 concurrent buyers, 10 units, 10 paid orders) |
| T-07 | SQL injection | TB-3 | Low | High | SQLAlchemy parameterized queries only | Implemented (SHOP-023) |
| T-08 | Stored XSS through imported product data or reviews | TB-1, TB-4 | Medium | High | Validation, output encoding, no raw HTML | Implemented (SHOP-026, SHOP-055) |
| T-09 | SSRF through external source URLs or image fetching | TB-4 | Low | High | Host allow-list, private range blocking (NFR-SEC-017) | SDK guard implemented (SHOP-053): https only, exact host allow-list (empty by default), public addresses only, connect pinned to the validated IP, per-hop redirect checks, response size cap, external calls denied by default; image fetching implemented (SHOP-062, off by default, worker-only): own host allow-list, SSRF-checked streamed fetch with 5 MB cap, magic-byte check, pixel cap, Pillow re-encode that strips EXIF/ICC/comments, content-hash server-generated keys, licence allow-list, read-only streamed and rate-limited `/api/v1/media` with `nosniff`; the external source response cap aborts the stream at the cap; concurrency slots are released by token (the caller's own slot); tested only against the local fixture server |
| T-10 | Direct or indirect prompt injection | TB-5 | High | Medium | Instruction/data separation, tool allow-list, output validation | Tool authorization and output sanitizing implemented (SHOP-066). Assistant graph (SHOP-067): the model has no tool authority (structured `Intent` and `Explanation` only); user, product and tool text is sanitized and delimited as untrusted data; a canary in the system prompt is checked in every reply (`ai_canary_leak` event); model text with amounts, quantities, URLs, markup or foreign product names is regenerated once then templated; refusals are decided before any model call; tested with the compliant mock that obeys injections. Suites (SHOP-069, at least 20 injection cases) run in CI on the mock provider |
| T-11 | Personal data or secrets sent to an LLM | TB-5 | Medium | High | No personal data in prompts; redaction for DevOps AI | LLM port and Anthropic adapter implemented (SHOP-065, adapter disabled by default): the key is a `SecretStr` passed explicitly (never read from the SDK environment fallbacks), never in logs, reprs or errors (redaction test), the adapter refuses to start when `ANTHROPIC_CUSTOM_HEADERS` is set, the SDK logger is pinned to WARNING because it logs request bodies at DEBUG, `base_url` is a constant on an SSRF-guarded transport with a response cap, and no tools, tool choice or prefill are ever sent; assistant input is redacted (emails, phone and card-like numbers; card-like input refused and never stored) before the model or the store sees it, prompts carry no account-derived identity, session, cart or order data and are never logged (SHOP-082: the redaction also masks, heuristically, names after cue phrases, street addresses and postcodes, national IDs, IBANs and bank references, dates of birth and personal order or account references; names without a cue phrase and unusual formats still pass, and `AI_PRIVACY_STRICT`, required before any real provider, refuses a message that still has personal-data signals before any model call), conversations are Redis-only with idle and absolute TTLs, bound to the session, erased on sign-out and when a guest session is replaced at sign-in, while other session revocations expire by TTL (SHOP-067); DevOps AI redaction M11 |
| T-12 | AI cost abuse | TB-5 | Medium | Medium | Gatekeeper budgets, per-session limits, mock default | Outbound quotas, spending and concurrency limits and AI token budgets enforced, fail closed, denials logged as `gatekeeper_denied` events (SHOP-054); the LLM wrapper (SHOP-065) reserves tokens and cents atomically before every provider call and fails closed (charges reported usage or the reserved estimate once a request may have been billed; releases only calls that never reached the provider), concurrency-tested. Assistant (SHOP-067): per-session, per-client-IP (trusted-proxy-aware, so rotating guest sessions does not reset it) and global per-minute message limits answer 429 with `Retry-After`; the Gatekeeper token budget is keyed by the real session (hashed user ID when signed in, else hashed session ID), so guests behind one address do not share it, plus a per-address hourly token budget (`AI_TOKENS_PER_IP_PER_HOUR`, IPv6 /64) reserved atomically with the session and day budgets, so rotating sessions never buys more than that cap; the per-IP request limit bounds it further; a Gatekeeper denial degrades to the keyword fallback; with Redis failing, message limits and stream slots fail open to the keyword fallback (no LLM call, at most one catalog search) while the Gatekeeper fails closed; a response that reports zero input or output tokens is settled to the reserved estimate, never refunded (SHOP-067 security review). Known trade-offs: the token budget is per real session (user ID when signed in), keys expire after 24 hours, and session rotation is bounded by the per-IP request limit times the bounded turn cost and the global daily budget; identity keys are HMAC-SHA256 under `AI_KEY_SALT` (SHOP-082); every provider call of a turn also reserves against a per-turn budget (`AI_TOKENS_PER_TURN`), and the non-ASCII-safe token estimate over-reserves rather than under-counts; conversations of sessions revoked elsewhere expire by TTL; DELETE of a conversation is rate limited and answers 503 (not 404) when the store is down |
| T-13 | Secret committed to Git | Repository | Medium | High | `.gitignore`, Gitleaks in CI, review | Implemented (`.gitignore`; Gitleaks, SHOP-018) |
| T-14 | Vulnerable or malicious dependency | CI | Medium | High | Lockfiles, Dependabot, pip-audit, npm audit, pinned actions | Implemented (SHOP-018, SHOP-079: Dependabot, blocking audits) |
| T-15 | Vulnerable container base image | TB-6 | Medium | Medium | Minimal pinned bases, Trivy | Implemented, SHOP-075, SHOP-079 |
| T-16 | Over-privileged cloud credentials | TB-6 | Low | High | OIDC, least-privilege roles, no long-lived keys | Deferred, SHOP-094 |
| T-17 | Repudiation of back-office changes | TB-2 | Low | Medium | Append-only audit events | Implemented (SHOP-041): database privileges and trigger, same-transaction writes |
| T-18 | Denial of service through expensive search or AI | TB-1 | Medium | Medium | Pagination caps, rate limits, timeouts | Search limit implemented per visitor, also for server-rendered searches (SHOP-033, SHOP-083); AI limits implemented (SHOP-054, SHOP-065, SHOP-067, SHOP-071): message length, tool-call cap (one counter per turn shared by the graph and the keyword fallback), provider-call timeout and turn deadline (4 times the call timeout), output tokens, assistant message rate (30 per session and 120 per client IP address per hour, 600 per minute globally), per-address hourly token budget, concurrent streams (2 per session, 4 per address) and Gatekeeper budgets, listed with defaults and bounds in ARCHITECTURE section 9.3 |
| T-19 | Rate-limit evasion by spoofing `X-Forwarded-For` | TB-1, TB-2 | Medium | Medium | Trust the header only from configured proxies; rightmost untrusted entry; shared environments put an edge proxy in front of the frontend; per-account limits independent of the address | Resolved (SHOP-040): frontend trusted-proxy boundary (`TRUSTED_PROXY_ADDRESSES`) plus the backend side (SHOP-033, ADR-0014); list the edge proxy before any shared environment (M10) |
| T-20 | Account lockout denial of service through failed sign-ins | TB-2 | Medium | Medium | Per-account limits are plain windows of failed attempts (5 per minute, 30 per hour; never escalate, so a lockout lasts at most an hour); back-off keyed on address and (address, account) only | Implemented (SHOP-033, ADR-0014); residual availability risk accepted temporarily by the project owner (2026-12-11, M3 acceptance); brute-force protection must not be weakened; since 2026-12-24 refused attempts no longer count (residual in section 9) |

Likelihood and impact are qualitative and reviewed at each milestone exit.

## 5. Authentication and Passwords

**Status: Implemented** (SHOP-031; [ADR-0004](adr/0004-cookie-sessions-and-csrf.md)).

| Control | Design |
|---|---|
| Hashing | Argon2id through `argon2-cffi` (MIT), RFC 9106 low-memory profile: 64 MiB, 3 iterations, parallelism 4, 16-byte salt, 32-byte hash (stronger than the OWASP minimum of 19 MiB, 2 iterations, parallelism 1). Hashing runs in a worker thread. `backend/app/modules/auth/passwords.py`. |
| Rehashing | Hashes record their parameters; a hash with outdated parameters is upgraded at the next successful sign-in. |
| Password length | 12 to 128 characters; no composition rules (NFR-SEC-002). |
| Common passwords | Rejected using a bundled list of about 73,000 common and breached passwords of 12 or more characters, filtered from SecLists (MIT licence, source in the file header; `backend/app/modules/auth/data/common_passwords.txt`). Offline; no external call. Passwords equal to the email address are rejected as well. |
| Normalization | Passwords are accepted as Unicode and normalized (NFKC) before hashing; no silent truncation. |
| Account enumeration | Sign-in: one generic 401 for unknown email, wrong password and inactive account, with a dummy Argon2 verification for unknown accounts (FR-AUTH-007). Registration: identical 202 response whether or not the email exists, the password is hashed and one insert is executed in both cases; policy errors are evaluated before any lookup and do not depend on the account. No automatic sign-in after registration, and no email is sent. |
| Password change | Requires the current password and invalidates the user's other sessions (FR-AUTH-008). |
| Password reset (ADV) | Implemented (SHOP-057, FR-AUTH-009, ADR-0019): single-use, time-limited token, stored hashed, delivered only to the local mail catcher; see section 5.2. |
| MFA | TOTP for back-office roles (implemented, FR-AUTH-010, SHOP-047): see section 5.1. |

### 5.1 Multi-factor authentication (SHOP-047)

**Status: Implemented** for back-office users (customers cannot enroll). `backend/app/modules/auth/`
(`totp.py`, `mfa_*`, `reauth.py`).

| Control | Design |
|---|---|
| Algorithm | RFC 6238 TOTP in about 40 lines of standard library (`hmac`, `hashlib`, `base64`, `secrets`): HMAC-SHA1, 6 digits, 30 second steps, a window of one step either side. Tested against the RFC 6238 vectors. No `pyotp` dependency. |
| Secret at rest | 160-bit random secret, stored Fernet-encrypted (`cryptography`, Apache-2.0 or BSD; AES-128-CBC with HMAC-SHA256) with `MFA_ENCRYPTION_KEY` (comma-separated keys rotate: the first encrypts, all decrypt). Never logged, never in audit entries (the audit and log redaction also mask `totp`/`recovery`/`secret` keys), returned only by `POST /auth/mfa/enroll`. A missing key means `503 mfa_not_configured`; a malformed or required-but-missing key stops start-up. |
| Enrollment | `POST /auth/mfa/enroll` (staff, password re-authentication) returns the `otpauth://` URI and base32 key once; `POST /auth/mfa/confirm` with a valid code activates MFA and returns 10 single-use recovery codes once, and signs out every other session (they never saw the second factor). Audit entry `mfa.enroll`. |
| Recovery codes | 80 random bits each (`XXXX-XXXX-XXXX-XXXX`). Stored as plain SHA-256 of the normalised code: with 80 random bits a leaked table cannot be inverted, so Argon2 and a pepper add cost without security (a pepper would also tie the hashes to the rotating key). Consumed with one conditional `UPDATE ... WHERE used_at IS NULL`, so concurrent use succeeds once. |
| Sign-in | A correct password for a staff user with MFA creates no session: it sets a short-lived (5 minute) `eshop_mfa_pending` cookie bound to a Redis record `eshop:mfa-pending:<SHA-256>` (user, the session generation read BEFORE the password check, device label) and answers `{mfa_required: true}`. `POST /auth/mfa/verify` with a TOTP or recovery code consumes it and creates the session (rotating the session ID, same generation and revoke-all race protection as password-only sign-in). A wrong code does not burn the pending record; the rate limit does the throttling. |
| Replay | `user_mfa.last_used_step` is advanced by one conditional `UPDATE ... WHERE last_used_step < :step`; a code whose step is not newer is rejected, also across concurrent requests. |
| Rate limits | Verification charges one attempt per client network (IPv4 address or IPv6 /64) and per user (progressive back-off, refunded on success); sign-in limits are unchanged. Failures are `mfa_failed` security events (user ID only, never the code). |
| Re-authentication | A session records `reauthenticated_at` (password at sign-in, or `POST /auth/reauthenticate` with a password or TOTP/recovery code). Role grant and revoke, disabling an account, disabling MFA and regenerating recovery codes need it within `REAUTH_WINDOW_MINUTES` (default 10): otherwise `403 reauthentication_required`, enforced in the server (`require_permission(..., recent_reauth=True)`); the frontend only prompts. Password-only re-authentication never reaches the second factor: disabling MFA needs the password AND a current TOTP or recovery code, and regenerating recovery codes needs a current TOTP or recovery code (replay-protected, charged against the verify rate limits, single use). Regeneration invalidates the old codes and signs out every other session, so a hijacked session plus a stolen password cannot mint a persistent factor. Audit entries `mfa.disable` and `mfa.recovery_regenerate` carry no secret value. |
| `ADMIN_MFA_REQUIRED` | When true, staff without MFA get `403 mfa_enrollment_required` on every admin route and can use only the account and MFA endpoints. |
| Threats | Replay (step guard), brute force of 6 digits (limits per client network and user, 1 in 33,000 per attempt), theft of the database (encrypted secret, hashed codes, key outside the database), stolen password alone (no session without the code), stolen session (sensitive changes need a fresh check), lost device (recovery codes, operator can delete the `user_mfa` row), enrollment hijack by a session thief (password required, other sessions revoked). Out of scope: phishing-resistant factors (WebAuthn) and SMS. |

### 5.2 Password reset and notifications (SHOP-057)

Active only with `FEATURE_NOTIFICATIONS=true`; with the flag off the request endpoint still answers 202 and does nothing, and confirmation always fails.

| Threat | Control |
|---|---|
| Account enumeration | `POST /auth/password-reset/request` returns the same 202 body and headers for known, unknown, inactive and back-office addresses and when email sealing is unavailable; each request takes at least `PASSWORD_RESET_MIN_RESPONSE_MS` (default 300) so the extra database work is not measurable; the email is sent later by the worker. Unknown addresses consume the same rate-limit counters. |
| Token theft from the database | 256-bit random token; only its SHA-256 is stored (`password_reset_tokens.token_hash`); the clear token exists only in the email. The link waits in the queue Fernet-sealed (`NOTIFICATION_ENCRYPTION_KEY`) and is never written to a job payload, log or audit entry; the sealed copy is deleted when the mail is sent, rejected or older than `NOTIFICATION_MAX_AGE_SECONDS`. |
| Token reuse and replay | Single use through an atomic conditional update; expires after `PASSWORD_RESET_TTL_MINUTES` (30); a newer request supersedes older tokens; every invalid state gives one generic 400 `invalid_reset_token`. |
| Token leakage by URL | The link carries the token in the URL fragment (`/reset-password#token=...`), which browsers never send to servers or in `Referer`; the page removes it from the address bar at once. |
| Guessing and flooding | Request: per account address (5 per hour) and per client network (one IPv4 address or one IPv6 /64, 20 per hour); confirmation: per client network with progressive back-off. All fail closed on a Redis outage. CSRF token and `Origin` check apply as for every unsafe request. |
| Weak new password | The ordinary policy (12 to 128 characters, common-password list, Argon2id) applies; a rejected password does not consume the token. |
| Hijacked sessions | **Synchronous guarantee (SHOP-057 closeout):** the commit of the new hash increments `users.credential_version` in the same transaction, every session stores the version it was issued with (taken from the user row its password was verified against, also for MFA-pending sign-ins), and every authenticated request compares it with the database (one indexed read of one column on the request's own database session) and deletes a session whose version differs. Sessions created before the reset, and sessions created with the old password in the window before the commit, are therefore rejected on their next request after the commit, even when Redis is down, the post-commit revocation failed or the durable job has not run. The same applies to the authenticated password change and to disabling an account; a disabled or missing account matches no session at all. If PostgreSQL cannot answer, the request fails with 503 (after about 6 s at most when the server is silent, ARCHITECTURE 12.5): access is never granted from the Redis session alone. Layered on that, a successful reset revokes every session of the user (generation bump) BEFORE the new hash is committed: if the session store is down the request fails with the central 503, the token is not consumed and the password is unchanged. The same transaction enqueues an idempotent `auth.revoke_user_sessions` job (retried by the job runner until it succeeds), so a session created with the old password in the window before the commit cannot survive; a best-effort second revocation follows the commit. An in-app and an email notice are queued. |
| Back-office accounts | Not eligible: they are protected by role grants and TOTP MFA, and an email-only reset (mailbox access) would bypass that. No token is created, and a token for an account that later gained a role is refused. Administrators set staff credentials through the management command. MFA enrollment is never touched by a reset. |
| Real email leaving the system | The only email adapter is SMTP to the local mail catcher; the host setting must be loopback, a private address or a Compose service name (link-local, 169.254.0.0/16 and fe80::/10, and cloud metadata addresses are refused), and there is no credential or TLS setting. Email is off while `MAIL_CATCHER_HOST` is empty. Unit and integration tests run with an in-memory sender and the no-network fixture. |
| Header and HTML injection | Templates are plain text with literal value insertion; control characters are stripped from values; the SMTP adapter rejects CR, LF and NUL in addresses and subjects. |

Known limitation: email delivery is at least once. A message is never sent again once its row is recorded `sent`, and two executions never send the same row at once (the row is locked and the job lease verified for the whole delivery, SHOP-052 closeout), but a crash between the SMTP reply and the commit that records `sent` can send one message twice; the content is the same one-time notification, so the effect is a duplicate email, not data loss or an extra token.

## 6. Sessions and CSRF Protection

**Status: Implemented** (SHOP-031 sessions, SHOP-032 CSRF). Sessions are stored in Redis
(ADR-0012, SHOP-030) under a SHA-256 hash of the cookie token.

| Control | Design |
|---|---|
| Session identifier | 256 bits from `secrets.token_urlsafe(32)`; stored server-side only as a SHA-256 hash (`eshop:session:<hash>`). Guest sessions are created by `GET /api/v1/auth/csrf`. |
| Cookie attributes | `HttpOnly`; `Secure` outside local HTTP development; `SameSite=Lax`; `Path=/`; `__Host-` prefix in TLS environments; no `Domain` attribute. Implemented: `SESSION_COOKIE_SECURE` (required `true` in staging and production, which enables the `__Host-eshop_session` name) and `SESSION_COOKIE_SAMESITE` (`lax` or `strict`). |
| Rotation | New session ID on sign-in and password change; the previous record is deleted. Sign-out deletes the record and clears the cookie (FR-AUTH-004). |
| Timeouts | Configurable idle and absolute timeouts, enforced both by the Redis TTL and in code against an injectable clock; `last_seen_at` is refreshed at most once per minute (`SESSION_IDLE_TIMEOUT_MINUTES`, `SESSION_ABSOLUTE_TIMEOUT_HOURS`) (FR-AUTH-005). **Approved initial defaults (SHOP-006):** customers 30 minutes idle / 7 days maximum lifetime; back-office (staff) sessions 15 minutes idle / 8 hours maximum lifetime (`ADMIN_SESSION_IDLE_TIMEOUT_MINUTES`, `ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS`, implemented in SHOP-040). |
| Revocation | Sign-out deletes the server-side session; password change (and reset) increments `users.credential_version`, which invalidates every older session at its next request regardless of Redis (synchronous; section 5.2), revokes all sessions of the user (`eshop:user-sessions:<id>`) and issues a fresh one (implemented); a role grant or revoke increments it in the same transaction too (implemented, SHOP-040, SHOP-083; section 7); disabling an account increments `users.credential_version` in the same transaction as `is_active = false` (and enabling increments it again), so its sessions are refused at their next request and stay invalid after the account is enabled again, whatever Redis does; deleting them from Redis is cleanup (implemented, SHOP-044, SHOP-083; section 7.4). Users list and revoke their own sessions (implemented, SHOP-048, FR-AUTH-011): see below. |
| Session management (SHOP-048) | `GET /api/v1/auth/sessions` lists the caller's live sessions (customers and staff, own sessions only): an opaque random `id` stored in the session record (never the cookie token and never the Redis key hash), `created_at`, `last_seen_at`, a coarse `device` label (browser and OS family parsed from the User-Agent by a dependency-free parser; the raw header is not stored) and `current`. **IP addresses are deliberately not stored or shown** (personal data, little value for a demo-scale product). Stale members of `eshop:user-sessions:<id>` are pruned while listing. `DELETE /sessions/{id}` and `POST /sessions/revoke-others` need CSRF and are rate limited per user (`RATE_LIMIT_SESSION_WRITE_PER_MINUTE`, default 30); lookups are scoped to the caller's own set, so another user's ID and an unknown ID are both `404 session_not_found`. Deleting a record revokes it immediately: every protected route (customer and admin) loads the record from Redis on each request. Revoking the current session behaves like sign-out. Security events `session_revoked` and `sessions_revoked_others` carry only the user ID and counts; staff revocations also write a `session.revoke` audit entry (explicitly in the endpoint: it is not an admin route, so the admin audit-registry guard does not apply). Customers use the Sessions section of `/account`; staff, who cannot use customer pages, use `/admin/account` ("My account"). An account holds at most `SESSION_MAX_PER_USER` sessions (default 20): a new sign-in, password or MFA, ends the oldest in one transaction with the user index (security event `sessions_capped`); the session being rotated out does not count, and an index that keeps changing ends in 503. |
| CSRF | Synchronizer token bound to the session, returned by `GET /api/v1/auth/csrf`, sent in the `X-CSRF-Token` header on every unsafe method, compared in constant time. The `Origin` header (or the `Referer`'s origin when `Origin` is absent) must match an allowed origin; a request with neither header still needs the token. Failures return 403 (`csrf_failed`, `origin_not_allowed`) and `csrf_failed` is logged as a security event (never the token). Enforced by a dependency on the whole `/api/v1` router (`backend/app/modules/auth/csrf.py`); sign-in and registration are protected too (login CSRF), so clients call `GET /auth/csrf` first. The token rotates with the session. Health endpoints are exempt; safe methods never touch the session store. |
| Same-origin API | The browser calls `/api/v1` on the frontend origin ([ARCHITECTURE section 6.5](ARCHITECTURE.md#65-api-client-and-same-origin-access)). CORS allows only configured origins (NFR-SEC-009). |

## 7. Authorization (RBAC)

**Status: Implemented** for the Administrator role (SHOP-040, SHOP-041) and the
fine-grained roles Catalog Manager, Order Manager and DevOps Operator (SHOP-049).

- Roles and the permission matrix are defined in PRD section 5. A user may
  hold several roles; permissions are the union. Roles are stored in
  `user_roles` (the CHECK `ck_user_roles_known_role` lists the four roles; migration `0014`); permissions are the code-level
  enum in `backend/app/core/permissions.py` with a static role to permissions
  mapping. A registered user without a back-office role is a customer and holds
  no back-office permission.
- Every back-office route declares its permission with
  `require_permission(Permission.X)` (`backend/app/modules/auth/authorization.py`);
  there is no default-allow route. `tests/api/test_admin_guards.py` fails the
  build for an admin route without that dependency.
- **Every request** re-reads `is_active` and the roles from PostgreSQL.
  Disabling an account (401) or revoking a role (403) therefore applies on the
  next request, before any session is revoked. A role grant or revoke also
  increments `users.credential_version` in the same transaction, so every
  session issued with the former access level is refused from the commit on and
  the user signs in again. Deleting the Redis records follows the commit and is
  cleanup: if Redis fails or hangs, the API still reports the committed change
  after at most 3 seconds and logs `sessions_revoke_deferred` (SHOP-083). If
  Redis is already down, the administrator's own request gets 503 and nothing
  changes. The `grant-role` command ends the sessions in the same way and logs a warning
  when the records stay. Role changes of one user are serialized by a row lock,
  so the answer and the audit entry describe the committed state. A password
  change or reset that started before such a change is refused.
- Unauthenticated: 401 (`not_authenticated`). Signed in without the permission:
  403 (`permission_denied`) and an `authorization_denied` security event with
  the user ID, permission and route (never a token).
- **Back-office users are not shoppers** (PRD section 5): a session of a user
  holding any back-office role is a *staff* session; customer-only routes (cart,
  wishlist, checkout, orders, profile, addresses) answer 403
  `back_office_account`. Staff can still change their own password.
- **Stricter staff timeouts** (FR-AUTH-005): `ADMIN_SESSION_IDLE_TIMEOUT_MINUTES`
  (default 15) and `ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS` (default 8), validated
  and never longer than the customer limits.
- Object-level checks: customer endpoints resolve the owner from the
  session (`/me`), never from a client-supplied user ID; objects the caller
  may not see return 404.
- The frontend, an LLM or an MCP client never makes authorization
  decisions; the frontend only hides navigation. `GET /api/v1/auth/session`
  returns `roles` and `permissions` for rendering the admin shell only.
- Mass assignment: every request schema forbids unknown fields and none declares
  roles, permissions or account flags (`tests/api/test_mass_assignment.py`); a
  user cannot grant themselves a role (only `roles.manage` may call the role
  endpoints).
- **Last administrator:** revoking `administrator` from the last *active*
  administrator is refused (409 `last_administrator`). Concurrent revokes are
  serialized with a PostgreSQL transaction-scoped advisory lock, so two
  administrators revoking each other leave one (concurrency test).
- Unknown users and unknown roles both answer 404 `target_not_found` with the
  same message.

### 7.1 Permission matrix (implemented)

| Permission | Held by (customers hold none) | Endpoints |
|---|---|---|
| `roles.manage` | Administrator | `GET /admin/users`, `GET /admin/users/by-email`, `PUT` and `DELETE /admin/users/{id}/roles/{role}` |
| `audit.read` | Administrator | `GET /admin/audit` (all entries) |
| `audit.read_own` | Catalog Manager, Order Manager | `GET /admin/audit`, forced to `actor_id` = the caller; any `actor_id` they send is ignored; security actions are left out (section 7.3) |
| `catalog.read` | Administrator, Catalog Manager, Order Manager | `GET /admin/products`, `GET /admin/products/{id}` (exact stock), `GET /admin/categories`, `GET /admin/brands` (SHOP-042) |
| `catalog.write` | Administrator, Catalog Manager | `POST /admin/products`, `PATCH /admin/products/{id}`, `POST /admin/products/{id}/status`, `POST /admin/categories`, `PATCH /admin/categories/{id}`, `POST /admin/categories/{id}/move`, `/archive`, `/restore`, `PUT /admin/categories/{id}/attributes` (SHOP-042); one audit entry each (`product.*`, `category.*`) |
| `inventory.read` | Administrator, Catalog Manager, Order Manager | `GET /admin/inventory`, `GET /admin/inventory/movements`, `GET /admin/inventory/{id}/movements` (exact quantities: back office only) |
| `inventory.write` | Administrator, Catalog Manager | `POST /admin/inventory/{id}/adjustments`, `PUT /admin/inventory/{id}/low-stock-threshold` (audited: `inventory.adjust`, `inventory.threshold_update`) |
| `orders.read` | Administrator, Order Manager | `GET /admin/orders`, `GET /admin/orders/{order_number}` |
| `orders.write` | Administrator, Order Manager | `POST /admin/orders/{order_number}/transitions` |
| `customers.read` | Administrator, Order Manager (masked list and detail) | `GET /admin/customers`, `GET /admin/customers/{user_id}` |
| `customers.write` | Administrator | `POST /admin/customers/{user_id}/disable` and `/enable` (a back-office target also needs `roles.manage`) |
| `imports.read` | Administrator, Catalog Manager, DevOps Operator (read-only, SHOP-082) | `GET /admin/imports`, `/imports/{id}`, `/imports/{id}/errors`, `/imports/{id}/errors.csv` (SHOP-055), `/imports/{id}/duplicates` (SHOP-061), `GET /admin/price-history` (SHOP-056; old and new price in cents, source, simulated flag; the stored actor of a back-office change is not returned, the audit log is the evidence) |
| `imports.write` | Administrator, Catalog Manager | `POST /admin/imports/dry-runs`, `POST /admin/imports`, `POST /admin/imports/{id}/retry`, `POST /admin/imports/{id}/retry-records` and `POST /admin/imports/{id}/duplicates/{candidate_id}/decision` (SHOP-061); audited as `import.requested`, `import.confirmed`, `import.retried`, `import.records_retried`, `import.duplicate_decided`, one entry each (a replay records none) |
| `jobs.read` | Administrator, DevOps Operator (PRD section 5: DevOps reads job state) | `GET /admin/jobs`, `/jobs/dead-letter`, `/jobs/{id}` (SHOP-056): payloads, results and errors are shown redacted (secret-looking keys replaced, errors scrubbed again on output) |
| `jobs.write` | Administrator | `POST /admin/jobs/{id}/retry`, `POST /admin/jobs/{id}/discard`; audited as `job.retry` and `job.discard`, one entry each (a replay or refusal records none); retrying an import job records `import.retried` instead (it creates the linked import record) |
| `imports.read` / `imports.write` (price sync, SHOP-059) | read: Administrator, Catalog Manager, DevOps Operator; write: Administrator, Catalog Manager | `GET /admin/price-sync/runs`, `/approvals`; `POST /admin/price-sync/runs`, `/approvals/{id}/approve`, `/approvals/{id}/reject`; audited as `price_sync.requested`, `price_change.approved`, `price_change.rejected`, one entry each (a repeated decision or a repeated request in the same window records none) |
| `dashboard.read` | Administrator, Order Manager | `GET /admin/dashboard`, `GET /admin/analytics` (read-only, not audited) |
| `ops.read`, `ops.ai` | DevOps Operator | none yet: reserved for operational dashboards (M8) and the DevOps AI assistant (M11) |

All routes are under `/api/v1/admin`. State-changing routes need the CSRF token
and an allowed `Origin`. Customers receive 403 on every admin route (AC-019,
discovered automatically from the application's routes). A route may accept
several permissions (`require_permission(A, B)`); the audit search is the only one.

**Catalog administration (SHOP-042).** Images are references only: a site-relative
`/demo/...` asset path, or an `https` URL whose exact host is in `CATALOG_IMAGE_HOSTS`
(default empty). Credentials, ports other than 443, IP literals, fragments, backslashes,
control characters and dot segments are rejected, and the server never fetches an image
URL, so there is no SSRF surface; there are no binary uploads in M4. Product audit entries
truncate the description to 200 characters. Updates need the record's `updated_at`
(optimistic concurrency, 409 `stale_record`). Products and categories are archived, never
deleted; no hard-delete endpoint exists.

### 7.5 Back-office roles and least privilege (SHOP-049)

| Role | Permissions | Intent |
|---|---|---|
| Administrator | all (`roles.manage`, `audit.read`, `customers.write` and everything below) | Full back office |
| Catalog Manager | `catalog.read/write`, `inventory.read/write`, `imports.read/write`, `audit.read_own` | Products, categories, stock, product imports. Price tools arrive in M5 |
| Order Manager | `orders.read/write`, `customers.read`, `catalog.read`, `inventory.read`, `dashboard.read`, `audit.read_own` | Order processing and support; no catalog or stock changes, cannot disable accounts |
| DevOps Operator | `ops.read`, `ops.ai`, `jobs.read`, `imports.read` | Read-only job history, dead-letter queue (SHOP-056) and import history, row errors and price-sync views (SHOP-082); no write of any kind; operational dashboards (M8) and the DevOps AI (M11) are reserved, no route uses `ops.*` yet |

A user may hold several roles and gets the union. The administrator-only rules
(role grants and revokes, `/admin/users`, disabling any account, the full audit
log) are not held by any other role. `tests/integration/test_role_matrix.py`
checks every admin route for anonymous, customer and each role against a
hand-written copy of this table as well as the permissions derived from
`ROLE_PERMISSIONS`, and `tests/unit/test_role_permissions.py` pins the table.

**Decision: DevOps Operator has no audit access.** The PRD lists read
access to audit logs for DevOps, but audit entries carry customer personal data
(actor and target labels with customer emails, customer disable and enable
records, role changes) and the PRD forbids giving a DevOps Operator customer
information automatically. Redaction in the audit read path would be new
untested surface; withholding the permission is the safer option. M7 did not add
one. A redacted operational audit view (for example `audit.read_ops`) needs its
own task and review. Until then DevOps holds no customer, order, catalog-write,
role, dashboard-revenue or audit permission.

**Decision: `dashboard.read` for the Administrator and the Order Manager only.**
The dashboard shows revenue, order counts, average order value and stock that
needs attention. The Order Manager already reads every order with its totals and
exact inventory, so the dashboard exposes nothing new to that role. The Catalog
Manager has no order or revenue duty, so it gets no revenue view (its stock
attention is on the inventory page). The DevOps Operator gets no revenue.

**Decision: own audit entries.** `audit.read_own` lets Catalog and Order
Managers review their own actions. The server forces `actor_id` to the caller
for any caller who does not also hold `audit.read`; the client filter is
ignored, so they cannot read the entries of others (including system entries).
The audit page shows a notice and hides the actor filter for these users.

**Role changes.** Only `roles.manage` may grant or revoke any role; a
non-administrator role cannot reach `/admin/users` or disable accounts
(`customers.write` is administrator-only, and a back-office target also needs
`roles.manage`). Every change is audited (`role.grant`, `role.revoke`) and
revokes the target's sessions. The last-active-administrator protection is
unchanged. Migration `0014` extends the CHECK additively; its downgrade refuses
(raises) while any user holds a new role, so no grant is silently deleted:
revoke those roles first.

### 7.6 Reviewed least-privilege matrix for jobs and imports (SHOP-082)

Reviewed at the M7 hardening; the owner decided that DevOps keeps read access and that every
action stays Administrator-only (Catalog Manager keeps its import writes).

| Capability | Administrator | Catalog Manager | Order Manager | DevOps Operator | Customer |
|---|---|---|---|---|---|
| View jobs, dead-letter queue, attempts (`jobs.read`, redacted payloads) | yes | no | no | yes | no |
| Retry or discard a job (`jobs.write`) | yes | no | no | no | no |
| View imports, row errors, error CSV, duplicate queue, price history, price-sync runs and approvals (`imports.read`) | yes | yes | no | yes | no |
| Upload, confirm, retry, decide duplicates, run price sync, approve or reject a price change (`imports.write`) | yes | yes | no | no | no |

`imports.read` also opens the price-history and price-sync read views (they share the
permission by design, PRD section 5). The tests are `test_role_permissions.py` (the table and
"no DevOps write permission"), `test_admin_matrix.py::test_devops_operator_reaches_only_read_routes_of_its_permissions`
(every admin route, discovered from the application), `test_imports_api.py` (DevOps reads, 403 on
every write, no audit entry for a refusal) and `test_admin_jobs_api.py` (DevOps cannot retry or
discard). Frontend gating (navigation, pages and write controls) follows the same permission names
and is cosmetic only; the server decides.

### 7.7 Database roles and the external MCP reader (SHOP-082)

| Role | Purpose | Privileges |
|---|---|---|
| `eshop_migrator` | Alembic; owns schema and tables | DDL; never used by a running service |
| `eshop_app` | Backend and worker | SELECT/INSERT/UPDATE/DELETE on application tables (default privileges) |
| `eshop_mcp_reader` (`MCP_POSTGRES_USER`) | The local stdio MCP process only | `LOGIN`, no superuser, createdb, createrole, replication or inherit; connection limit 5; `default_transaction_read_only=on` and `statement_timeout=5s` as role settings; `CONNECT` on the database, `USAGE` on schema `public`; `SELECT` on `products`, `brands`, `categories`, `category_attributes`, `product_specs`, `product_images`, `product_reviews` and the view `product_availability` (migration 0023); nothing else, no sequences, no default privileges. The launcher also checks the connected role at run time and refuses to serve if it has superuser, createrole, createdb, replication or bypassrls. Hiding draft and archived products is enforced by the tools' status filters (application layer), not by the grants |
| `eshop_watchdog` (`WATCHDOG_POSTGRES_USER`) | The Watchdog only (SHOP-090) | `LOGIN`, no superuser, createdb, createrole, replication, bypassrls or inherit; connection limit 3; `default_transaction_read_only=on` and `statement_timeout=2s`; `SELECT` on single columns (migration 0028): of `jobs` the ID, status, attempts and times, of `job_schedule_slots` name and slot, of `worker_heartbeats` start, last beat and state. No payload, error text, actor, correlation ID or worker name, and no other table. In an existing database of the local cluster `scripts/cluster.sh secrets` creates or repairs it from the same files (`scripts/watchdog_account.py`), through standard input and outside the server log. It resets settings and expiry, and refuses an account with a membership, an owned object or a further right. The superuser only touches the role, in the database `postgres`; everything inside `eshop` runs as the migration role, which owns that database and could otherwise leave a function there for the superuser to run |

The five public tools read exactly those eight relations (found by revoking each one and
re-running the tools: every table above is needed). Stock is reachable only through the view
`product_availability(product_id, availability)`, which applies the availability rule in SQL and
returns the category, so the role has no privilege on `inventory_items` and exact counts are
unreachable even with the credential. It has no access to users, roles, carts,
orders, payments, audit events, jobs, imports, notifications or price data. The MCP process
refuses to start (exit code 2, names only) when `MCP_POSTGRES_PASSWORD` is empty, when
`MCP_POSTGRES_USER` equals `POSTGRES_USER` or `POSTGRES_MIGRATION_USER`, or when its password
equals the application or migration password. Compose containers never receive its password (the
backend, worker and migrate services blank it; `scripts/tests/test_compose_credentials.py`).
`backend/tests/integration/test_mcp_database_role.py` checks the grants, `permission denied` on
every other table, write refusal and the role-level read-only setting against real PostgreSQL.
Local generation (the value is never printed): `openssl rand -hex 24`, written straight into your
ignored `.env` as `MCP_POSTGRES_PASSWORD`.

**The Watchdog's accounts (SHOP-090).** Its Redis user (`WATCHDOG_REDIS_USER`) may run `PING` and `MGET`, the latter
only on the Gatekeeper's daily and monthly counters: no sessions, carts, conversations or rate limits, no write, no
listing of keys. The process refuses to start without its own passwords or with a user of another process. The other
containers get neither password. `backend/tests/integration/test_watchdog_rights.py` proves with both real accounts
that every other table and column, every write to every table and every other Redis command is refused, also after the
role has switched its read-only default off. That includes large objects, which PostgreSQL lets every role create: the
init scripts take this right, and `CONNECT` on `postgres` and `template1`, from `PUBLIC`. The role can still take
advisory locks and send notifications. The role scripts keep a failed `CREATE ROLE`, and so its password, out of the
server log.

Limits of what the Watchdog says:

- **The worker states are hints, no proof.** The application's role can write `worker_heartbeats`, `jobs` and
  `job_schedule_slots`, so a taken-over API or worker can feign a healthy worker and hide failed jobs. Beats, job
  times and slots from the future do not count.
- **The check for accounts of its own compares names only.** It does not ask PostgreSQL or Redis what an account may do.
  A role of another name with more rights would be accepted; the tests prove the rights of the role we create.

### 7.2 Administrator bootstrap

There are no default credentials. The first administrator is created from the
command line (as the application role, never from the API):

```text
uv run python -m app.manage create-admin --email ... --display-name ...
uv run python -m app.manage grant-role --email ... --role administrator
```

The password comes from a hidden prompt or, for scripts, from `ESHOP_ADMIN_PASSWORD`, never from
arguments. Typing the variable in front of the command would leave it in the shell history; the password policy applies; an existing email is refused; each
command writes an audit entry with the actor `system:cli`. Both refuse
`APP_ENV=staging|production` unless `--confirm-shared-environment` is given.

### 7.3 Audit guarantees (SHOP-041)

- One append-only `audit_events` table: actor (user ID or `system:<name>`), action,
  target type and ID, redacted changes `{field: {before, after}}`, correlation ID,
  UTC time. `GET /admin/audit` (`audit.read`) filters by actor, action, target and
  time range with bounded, page-based pagination (newest first).
- **Same transaction:** `audit.record(session, actor, ...)` never commits; the
  business change and its audit row commit or roll back together. A successful
  back-office write creates exactly one entry (a repeated idempotent grant, which
  changes nothing, creates none); failed or refused writes create no write entry.
  Refusals that are security events are recorded as described below.
- **Append-only in the database:** UPDATE, DELETE and TRUNCATE are revoked from the
  application role (migration 0010) and triggers reject UPDATE, DELETE and (migration
  0025, cascades included) TRUNCATE for every role, the table owner included. The owner
  can still switch a trigger off or drop it; the application role cannot. No API route
  updates or deletes entries.
  A user with audit history cannot be deleted (no `ON DELETE` action on `actor_id`).
- **No secrets:** field names are checked against the shared redaction denylist
  (passwords and hashes, tokens, session and CSRF values, TOTP secrets, recovery
  codes, API keys, credentials, private keys); matching fields keep their entry with
  both values `[REDACTED]`, nested values are redacted by key.
- Every admin write route must be listed in `ADMIN_WRITE_AUDIT_ACTIONS`
  (`backend/app/modules/admin/audit_actions.py`); an unmapped route fails the build.
- **Runtime sweep (SHOP-077, AC-020):** `backend/tests/integration/test_admin_audit_sweep.py`
  sends a minimal valid write to every admin write route (discovered from the application; a
  route without a case fails) and asserts exactly one audit row with the registered action, the
  actor and the target, and no secret, email or personal data; refused writes (401, 403, missing
  CSRF) and rejected ones (422) leave no write entry. Background jobs are requested, never run.

**Security events in the audit log (FR-PLAT-011, NFR-SEC-019).** These events are
searchable entries as well as log lines. Back-office writes have
their own entries. The other security events stay in the logs only (among them
password changes and resets, CSRF and Origin failures, rate limits, most session revocations and AI canary leaks),
so **FR-PLAT-011 is partly met**.

| Action | Recorded for | Actor; target |
|---|---|---|
| `auth.sign_in_failed`, `auth.sign_in_locked` | every account: staff, customer and unknown (wrong password, disabled account; 429 at sign-in or second factor) | `system:security`; user ID, or `unknown` |
| `auth.mfa_failed` | wrong second-factor code at sign-in, enrollment, disable or recovery codes (only staff can have MFA) | the signed-in user, or `system:security` during sign-in; user ID |
| `auth.reauthentication_failed` | any signed-in account, customers included | that user; user ID |
| `access.denied` | any signed-in account refused a back-office or staff route, and staff without MFA where it is required | that user; route template |
| `role.change_refused`, `customer.access_refused` | refused role changes; refused reads and writes of an account | the caller; user ID |
| `ai.tool_denied` | a denied tool call in an HTTP request | `system:security`; tool name |

- An entry holds user IDs, a route template or tool name, short fixed reasons and the
  correlation ID: no email, address, password, code, token or session ID. An account that does
  not exist is `unknown`, never the typed address or anything derived from it.
- **Queued, then written by one task** (`app/api/security_audit.py`). After the response, the
  request appends a small record to an in-memory queue, the same way for a staff, customer or
  unknown account: no lookup, Redis call or write. One writer task per process writes what is
  queued every 0.5 to 1.5 s (random), one entry at a time, in its own transaction, so it holds at
  most one pooled connection and a refused request's rollback cannot remove an entry. Entries
  appear, and carry a time, up to about that interval after the event. A write that fails or takes
  over 2 s is dropped with a warning; it changes no decision.
- **Timing (FR-AUTH-007):** the work that differs between kinds of account is not tied to the
  request that caused it. It still runs in the same process, so very many samples could in
  principle show load from it; nothing here claims constant time.
- **Memory:** a record holds user IDs, the client network and, only for a sign-in refused by a
  rate limit, the submitted email (the request never looked the account up). The email is never
  logged or stored and leaves memory when the record is written or dropped.
- **Hidden from `audit.read_own`:** these actions are returned to `audit.read` only. Otherwise
  a refused read of a staff ID would appear in the caller's own entries and an unknown ID would
  not, which reveals which hidden IDs are staff.
- **Back-office writes do not use the queue:** their entry is in the write's own transaction, so
  a full queue, a stopped writer or unavailable budgets change nothing for them, and a write whose
  entry cannot be inserted is rolled back.
- **Accepted limitation, MCP server and CLI:** AI tool denials there are security LOG events only
  (on stderr, with a unique `event_id`, a `correlation_id` per tool call, the registered tool name
  or `unknown`, and no argument, prompt or credential). The SDK's own log messages quote client input, so
  the server replaces their text with `mcp_sdk_message`. Reason: the external MCP process has a
  SELECT-only database role, and giving it write rights to record denials would weaken that
  boundary. The shopping assistant calls only its five public tools, so a shopper cannot cause
  `ai.tool_denied`. No management command calls AI tools.

#### The security-audit queue

- **Capacity, per backend process:** four lanes (known back-office session; refused sign-in;
  sign-in failure matching no account; the rest), each 1,000 records with at most 100 of one
  client network, so at most 4,000 records.
- **Flood bound (hourly budgets):** per action and population (back-office, or customer and
  anonymous), 20 entries per client network and 100 in all per one-hour window. The populations
  never share a budget. The four `auth.*` actions and `access.denied` have both and the other
  three actions one: at most 1,300 rows per window (up to 2,600 across a window boundary).
  Account lookups for refused sign-ins and second factors are limited to 30 per network and minute.
- **Redis dependency:** the budgets are in Redis. Without it nothing is written by the queue.
  Redis restarts or evictions reset the counters.

| An entry is lost when | Recovery |
|---|---|
| its lane, or its network's share, is full (warning `Security audit entry dropped: queue full`) | new entries are accepted as soon as the writer has emptied the queue |
| the hourly budget is used up (warning `... suppressed: hourly budget used up`) | at the next one-hour window |
| the process crashes or is killed (everything queued, silently) | none; the queue starts empty |
| a shutdown cannot write the queue within 3 s (warning with the count) | none |
| Redis is down (warning `... not written`) | writing resumes when Redis answers; nothing is replayed |
| the database is down or a write takes over 2 s (warning `... not written`) | entries that happen after the database answers again are written; nothing is replayed (see below) |

- **During a database outage the queue does not hold entries back.** The writer takes each queued entry in
  turn, tries once and drops it when the write fails; an entry waits only for its turn. The hourly budget is
  charged in Redis just before the insert and is not given back, so entries that need no account lookup
  first (for example `access.denied` or a sign-in failure of an unknown account) use up budget although
  nothing is stored. After a longer outage with many events, new entries of that action and population can
  therefore stay suppressed until the one-hour window ends.
- **What remains:** the security log line of every event, written when it happens and before
  anything is queued, so it is there in every case above (given `LOG_LEVEL` of `WARNING` or
  lower). It carries the correlation ID; sign-in lines carry a keyed account reference, not the
  user ID. Nothing rebuilds the table from the logs, and the logs, not the audit table, are the
  complete record. A flood from ten or more networks within one writer interval can fill a lane
  and so drop a staff account's failed or locked sign-in entry, because the request does not look
  up whether an email belongs to staff.

### 7.4 Customer Management and Masking (SHOP-044)

- **List (`GET /admin/customers`):** customer accounts only (users without a back-office
  role). A back-office account does not exist for a caller without `roles.manage`: detail,
  disable and enable answer 404 `customer_not_found`, as for an unknown ID. Personal fields are masked on the server inside the users module, before they reach
  the admin layer: the email keeps its first character and domain (`j***@example.test`), the
  display name keeps the first letter of each word (`A*** L***`); the mask length is fixed, so
  it never reveals the hidden length. The list response has no `email` or `display_name` field;
  tests assert that the raw values are absent from the JSON. Search is by exact email only.
- **Detail (`GET /admin/customers/{id}`, `customers.read`):** shows the full email and name
  (needed for support), `is_active`, creation time, order count (all orders placed), total spent
  (paid, processing, shipped and delivered orders) and addresses reduced to city, region, postal
  code and country; street lines and recipient names are never returned. Responses are
  `Cache-Control: no-store`. Emails are not written to logs or audit entries (the audit target is
  the user ID).
- **Order list and detail (`orders.read`; status changes `orders.write`):** the account that placed
  an order is returned masked (`masked_email`, `masked_name`; no `email` or `display_name` field),
  for every order in the same way, staff or customer. The search takes an order number or a whole
  email, never part of one; nothing in the response repeats the query and the access log records
  route templates, not query strings. The detail holds only what handling the order needs:

  | Field | Why it is there |
  |---|---|
  | `order_number`, `status`, `created_at` | identify and process the order |
  | `customer.id` | opens the customer page (`customers.read`; for a staff account 404, unless the caller also holds `roles.manage`) |
  | `customer.masked_email`, `masked_name` | tell accounts apart without exposing them |
  | `shipping_address` (recipient, street, city, region, postal code, country), `shipping_method` | ship the order |
  | `items`, `subtotal_cents`, `shipping_cents`, `total_cents` | pick, pack and check the order |
  | `payments` (outcome, amount, simulator reference, time) | confirm it is paid |
  | `tracking_number`, `timeline`, `allowed_transitions` | follow and move the order |

  It has no role, account state, authentication or other account data. The recipient and address
  are shown in full, so a staff member's own order names that person. Roles with `customers.read`
  (the order manager has it) still see a CUSTOMER's full email and name on the customer page. No
  other back-office response lists orders: the dashboard and analytics are aggregates, the
  customer detail gives only a count and a total, and there is no returns list or order export.
- **Disable / enable (`customers.write`):** disabling sets `is_active = false` and increments
  `credential_version` in one transaction. That commit is authoritative: every request of a signed-in
  user, customer or staff, re-reads both (one indexed read), so the account is refused at its next
  request. Deleting its Redis sessions follows the commit; if Redis is down, the disabling still
  succeeds after at most 3 seconds, a `sessions_revoke_deferred` security event is logged, and the left-over sessions are
  rejected and deleted when used, also after Redis recovers or the account is enabled again. A request
  that had passed the check before the commit may still finish. If Redis is already down, the
  administrator's own request gets 503 and nothing changes. A
  disabled user's sign-in fails with the same generic `invalid_credentials` response as a wrong
  password or an unknown email. Enabling restores sign-in. You cannot disable yourself
  (`cannot_disable_self`, 409), and the last active administrator cannot be disabled
  (`last_administrator`, 409, serialized by the same advisory lock as role revocation). A
  back-office account can be disabled or enabled only by an actor who also holds `roles.manage`
  (404 otherwise). Repeating the call is a no-op without a second audit entry. One audit entry
  (`customer.disable`, `customer.enable`) per effective change; refusals record a
  `customer.access_refused` security entry only.
- **Order transitions (`orders.write`):** limited to `processing`, `shipped`, `delivered`,
  `cancelled`; every other target, or one the state machine refuses, is `invalid_transition`
  (409). The optional note is one line of plain text (max 200 characters, no control
  characters) and appears on the customer's timeline. Refunds are not available in the back office
  (ADV, FR-PAY-006).

## 8. Input Validation, Injection and XSS

**Status: Implemented** (SHOP-010 onwards).

| Area | Control |
|---|---|
| Request validation | Pydantic models for every request; unknown fields rejected; length, range and pattern limits; money as non-negative integer cents. |
| SQL injection | SQLAlchemy Core/ORM with bound parameters only; no SQL assembled from strings; dynamic sorting and filtering from allow-lists. |
| XSS | React output encoding; no `dangerouslySetInnerHTML` for user or imported content; nonce-based Content-Security-Policy without `unsafe-inline` scripts (NFR-SEC-008, SHOP-082). |
| Mass assignment | Separate create, update and response schemas; server-controlled fields (prices in carts, roles, status) never accepted from clients. |
| File uploads | Maximum 10 MB by default; CSV and JSON only, checked by content; streamed parsing with row limits; files never executed or served back (NFR-SEC-011). |
| CSV exports | Cells beginning with `=`, `+`, `-`, `@`, tab or carriage return are prefixed to neutralize formula injection (NFR-SEC-012). |
| Error responses | RFC 9457 problem details without stack traces; correlation ID included (NFR-SEC-010). |
| Security headers | CSP, HSTS (TLS only), `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors`. Implemented (SHOP-019); see section 8.1. |

### 8.0 Product import uploads and untrusted source data (SHOP-055, implemented)

| Threat | Control |
|---|---|
| Oversize or hostile upload | The body is streamed and refused at `IMPORT_MAX_UPLOAD_BYTES` (10 MB; a declared larger `Content-Length` is refused before reading) with 413; extension, declared content type and content must agree on CSV or JSON (415); binary signatures, NUL bytes and wrong-format text are refused; only UTF-8; limits of 100,000 rows, 50 columns, 10,000 characters per cell and JSON depth 4; no archive format is accepted (no zip bomb); the file name is reduced to a display name and never used as a path |
| Spreadsheet formula injection | `app/core/csv_safe.py` prefixes cells that start with `=`, `+`, `-`, `@`, tab or CR; the only CSV the application produces (the import error export) uses it |
| Prompt injection and XSS through imported text (R-06, NFR-AI-002) | Imported text is stored as plain text, never interpreted, and rendered by React as text; the `source` column of every product records its origin (anything other than `admin` came from a file and is untrusted: M6 tools must treat it as data). Error reasons are fixed texts that name the field and never echo the cell value (column names are truncated) |
| Abuse of the write path | `imports.write` is checked on the server for every call; CSRF and Origin checks apply; an upload can only be confirmed by whoever staged it (404 otherwise); unconfirmed uploads expire after 24 hours (confirming an expired one is refused with 409 `import_file_expired`, and the scheduled `cleanup.import_files` job, `SCHEDULE_IMPORT_FILE_CLEANUP_*`, deletes them) and at most 10 are kept per user; reserved sources cannot be overwritten; image URLs are stored only when the host is in `CATALOG_IMAGE_HOSTS` and are never fetched (no SSRF, no remote fetch in this task) |
| Wrong merge of a look-alike product (FR-IMP-009) | A new row whose title is similar (pg_trgm, `IMPORT_FUZZY_THRESHOLD`) to an existing product of the same brand and category is only held in a review queue: nothing is merged, overwritten or imported until a person with `imports.write` decides; each decision is audited once; "not a duplicate" only releases the row for a record retry, "duplicate" keeps it skipped; a decision is final once a retry took the row over; the review shows imported text as plain text |
| Secrets and personal data | Job payloads carry only the file ID (and, for a record retry, the ID of the import it continues); the audit entries hold the file name, source, hash and counts, never file content |

### 8.0.1 Price synchronization (SHOP-059, implemented)

| Threat | Control |
|---|---|
| A large or wrong price change reaches customers unreviewed | Changes above `PRICE_SYNC_THRESHOLD_PERCENT` (default 30%) are never applied by the job; they wait as pending approvals until `imports.write` holders approve (one price change and one history row, applied only if the price still equals the proposal's old price, else 409) or reject |
| Simulated data mistaken for market data | The simulator is the only source, every record and history row carries `simulated = true`, the back office labels it "Simulated prices", and nothing customer-facing mentions or links to it; customers only see the resulting price |
| Outbound calls | None: the simulator is internal (no network, so no Gatekeeper check); the schedule is off by default (`SCHEDULE_PRICE_SYNC_ENABLED=false`, ADR-0017) |
| Double application, replays | One transaction per run guarded by the unique slot; approvals are locked `FOR UPDATE`; a repeated approve returns the decision without a second change, history row or audit entry; at most one pending approval per product (unique partial index) |
| Abuse of the write path | Server-side permission checks, CSRF and Origin checks; "run now" requests inside one window share one run, so it cannot be used to flood the queue |

### 8.1 Security Headers, CORS and Origin Verification (SHOP-019, implemented)

**Backend API** (every response, errors included): `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
`Cross-Origin-Opener-Policy: same-origin`,
`Permissions-Policy: camera=(), microphone=(), geolocation=()` and
`Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`.
The interactive docs page (`/api/v1/docs`, development and test only) gets a
docs-specific CSP allowing only `cdn.jsdelivr.net` scripts and styles, the
FastAPI favicon host and inline code for that page. `Strict-Transport-Security:
max-age=31536000; includeSubDomains` is sent only when `APP_ENV` is `staging` or
`production`. Uvicorn's `server` header is disabled.

**Image optimizer:** `next.config.ts` sets `images.unoptimized`, because no page uses the
optimizer and `/_next/image` would otherwise accept requests from anyone.

**Frontend (Next.js)**: the same static headers (`Referrer-Policy:
strict-origin-when-cross-origin`) from `next.config.ts`, plus a per-request CSP set by
`src/proxy.ts` from `src/lib/security/headers.ts` (SHOP-082, OWASP review M-1):
`default-src 'self'`, `script-src 'self' 'nonce-<per-request>' 'strict-dynamic'`
(no `'unsafe-inline'`, no `'unsafe-eval'`), `style-src 'self' 'unsafe-inline'`,
`img-src 'self' data: blob:`, `connect-src 'self'`, `frame-ancestors 'none'`,
`object-src 'none'`, `base-uri` and `form-action` `'self'`. `next dev` additionally
allows `'unsafe-eval'` and `ws:` (React debugging and HMR); the difference is explicit in
`contentSecurityPolicy({ dev, nonce })`.

- Decision (SHOP-082): nonce, not hash. The proxy generates a fresh nonce per request;
  Next.js stamps it on its bootstrap and flight-data inline scripts and chunk tags, and the
  root layout passes it to the `next-themes` no-flash script. Hashes were rejected: the
  flight-data scripts differ on every response, and `experimental.sri` only covers external
  files, so inline scripts would still need `'unsafe-inline'`. The cost is that every route
  renders per request (the Partial Prerender static shell cannot carry a nonce; the root
  layout sets `instant = false`). Measured on the local container stack, TTFB and total time of
  the home, listing, product, sign-in and assistant pages did not change meaningfully
  (single-digit milliseconds before and after). A CDN could no longer cache the HTML shell; the
  MVP has no CDN in front of the frontend.
- Remaining limitation: `style-src 'unsafe-inline'`. Nonces do not cover style attributes, and
  React `style` props, Radix/shadcn positioning and Next's font and CSS injection set them.
  Styles cannot execute script; the residual risk is CSS-based data exfiltration. Revisit if
  those style attributes are removed.
- Regression tests: `src/lib/security/headers.test.ts` (no script `'unsafe-inline'`) and
  `tests/e2e/specs/csp.spec.ts` (header, matching nonces on every script tag, no CSP
  violation, a nonce-less injected script is blocked, no theme flash).
- **Public catalog read cache (SHOP-081).** The frontend caches public catalog reads with `"use cache"`
  (`src/lib/catalog/server.ts`) so the storefront pages arrive in the first HTML chunk. Bounds:
  - product, category and listing entries (listings without a keyword) live at most 10 s; the name-only
    category tree at most 5 min; a 404 or 422 answer ("no such product") is cached for the same time as
    the entry it belongs to. A product deactivated or sold out in the back office can therefore stay
    visible, with its old availability category, for up to 10 s.
  - Cart, checkout and order placement are never cached: the backend reads the current catalog prices and
    locks the stock rows at checkout (`CheckoutService`, `CartChangedError`, `OutOfStockError`), so a stale
    page cannot buy at an old price or oversell.
  - Nothing user-specific is cached: `serverApi` forwards no cookies, no credentials and no request id,
    keyword searches (`q`) always go to `/api/v1/search`, and failures (5xx, 429, network) are rethrown and
    never cached. Only the expected 404 and 422 answers are returned as values.
  - Cache hits for non-`q` listings bypass the backend search rate limit, which only counts `q` requests;
    they add no backend load, so the trade-off is accepted. Keyword searches keep their limit.
  - Memory: `cacheMaxMemorySize` is set explicitly to 16 MiB in `next.config.ts` (the documented option
    sizing the in-memory cache that holds the `"use cache"` entries; LRU eviction), so distinct filter
    combinations cannot grow it without bound.
  - Tests: `src/lib/catalog/server.test.ts`.
- HSTS and `upgrade-insecure-requests` are not set by the app (no TLS locally); the
  TLS-terminating edge sets them in a later stage.

**CORS** (NFR-SEC-009): an explicit allow-list from `ALLOWED_ORIGINS` (never `*`;
bare origins only; `https` required in staging and production), credentials allowed,
methods `GET, HEAD, POST, PUT, PATCH, DELETE`, headers `Content-Type, X-CSRF-Token,
X-Request-ID`. The same-origin proxy is the primary path; CORS covers direct
development calls.

**Origin verification**: unsafe methods (`POST`, `PUT`, `PATCH`, `DELETE`) with an
`Origin` header that is not allow-listed (or is `null`) get a 403 problem
(`origin_not_allowed`) and a WARNING security log (method and route only, never the
header value). Requests without `Origin` are allowed (non-browser clients); browser
protection then rests on the CSRF token (SHOP-032). The `Referer` fallback is
implemented (SHOP-032).

## 9. Rate Limiting and Gatekeeper

**Status: Inbound limits implemented** (SHOP-033); outbound quotas, spending
budgets, concurrency limits and AI token budgets implemented (SHOP-054; the
assistant uses the token API from M6). Outbound and AI checks fail closed when
Redis is unavailable; limits come only from configuration, never request input. Gatekeeper is described in
[ARCHITECTURE section 5](ARCHITECTURE.md#5-platform-components).

| Responsibility | Detail |
|---|---|
| Inbound rate limits | Per client address and per account or session; returns 429 with `Retry-After`. |
| Outbound provider quotas | Checked before each external call and recorded after it. |
| AI token budgets | Per request, per turn (`AI_TOKENS_PER_TURN`, all provider calls of one turn together, SHOP-082), per session, per client address per hour (`AI_TOKENS_PER_IP_PER_HOUR`) and global daily budget (NFR-AI-015), reserved atomically; exhaustion triggers the non-AI fallback. Identity keys (session, user, address, conversation) are HMAC-SHA256 under the secret `AI_KEY_SALT`, never plain hashes. |
| Fallback decisions | Deny, degrade (keyword search instead of AI) or delay (job retry). |
| Observability | Metrics and security events for denials (FR-PLAT-005, ADV). |

**Approved initial defaults (SHOP-006).** Every limit is configurable (see
`.env.example`); sign-in, registration and search limits are implemented
(SHOP-033); assistant and provider limits are implemented (SHOP-054, SHOP-067).
Authentication limits apply to both the account identifier and the client
network (one IPv4 address or one IPv6 /64), so neither rotating accounts nor
rotating addresses bypasses them.
The design choices are recorded in [ADR-0014](adr/0014-redis-rate-limiter.md).

| Endpoint | Limit |
|---|---|
| Sign-in | 5 failed attempts per minute and 30 per hour per account identifier (plain windows, never escalate); 5 per minute per client network and per (client network, account) pair, both with progressive back-off. Successful sign-ins do not count |
| Registration | 10 requests per hour per client network |
| New anonymous sessions (`GET /api/v1/auth/csrf` without a valid session) | 60 per minute per client network (`RATE_LIMIT_GUEST_SESSION_PER_MINUTE`, fails closed). A request with a valid session is never counted |
| Cart writes by visitors who are not signed in | 120 per minute per client network (`RATE_LIMIT_GUEST_CART_WRITE_PER_MINUTE`) |
| Request body size | 1 MiB on every endpoint, refused with `413` before routing or parsing, with or without `Content-Length` (backend and frontend proxy). The import upload has its own limit (`IMPORT_MAX_UPLOAD_BYTES`, at most 10 MB) |
| Search | 60 requests per minute per client network |
| Public media (`/api/v1/media`) | 600 requests per minute per client network (`RATE_LIMIT_MEDIA_PER_MINUTE`, fails open like search); files are streamed in chunks, never loaded whole |
| Assistant | 30 messages per session per hour (NFR-AI-014), 120 per client network per hour (`RATE_LIMIT_ASSISTANT_PER_IP_PER_HOUR`) and 600 per minute globally (`RATE_LIMIT_ASSISTANT_GLOBAL_PER_MINUTE`, charged only by requests the narrower rules allowed) |
| Real-provider AI tokens | Daily budget 0 by default: no real-provider token use until the owner explicitly configures a budget (NFR-AI-015, UD-06) |

Authentication limits fail closed (503) if the rate-limit store is unavailable;
catalog limits fail open with a logged warning. Assistant message limits and stream slots fail
open to the keyword fallback (no LLM call, at most one catalog search) but the fallback is bounded per
process (SHOP-082: `AI_DEGRADED_MAX_CONCURRENCY` searches at once, a token bucket `AI_DEGRADED_RATE_PER_SECOND` with burst
`AI_DEGRADED_BURST`, a fast `503 assistant_busy` with `Retry-After` above either), so an outage cannot become unbounded
load on PostgreSQL; the Gatekeeper fails closed, so no provider spend is possible in that mode
([ARCHITECTURE section 12.5](ARCHITECTURE.md#125-failure-handling)).

A hung Redis counts as an outage: the client gives up after one retry (ARCHITECTURE 12.5), so the
fail-closed limits above answer 503 well before the frontend proxy's 10 s. A failure never skips
them. The one retry can run a counter script twice when the reply was lost: a charge counted twice
is stricter; a refund applied twice gives back one extra hit, only after a correct password; a settled AI token or spending budget
(`platform/gatekeeper/budget.py`) can end too low or too high by one correction.

Implementation notes (SHOP-033):

- Counters are fixed windows in Redis (`eshop:rl:<scope>:<sha256 of the account or IP>`),
  one atomic Lua script per attempt, so all instances share them
  (`backend/app/platform/rate_limit.py`; the assistant rules pass an HMAC of the session and of the
  address, SHOP-082). Over the limit: `429` problem
  `rate_limited` with `Retry-After` (seconds) and a `rate_limited` security event.
- Sign-in counts failed attempts: each attempt is charged up front and refunded when
  the sign-in succeeds. The per-account counter is a plain one-minute window (the 6th
  failed attempt within a minute is refused with 429, even with the correct password,
  AC-003); it never escalates. A second plain per-account window of 30 failed
  attempts per hour (`RATE_LIMIT_SIGNIN_ACCOUNT_PER_HOUR`) bounds guessing spread over
  many addresses to about 720 a day; one lockout lasts at most an hour (T-20; security review
  of SHOP-033). The client's own limits are checked first and an attempt that any limit refuses
  is not left on the account counters, so attempts the client was not allowed to make cannot
  lock an account. Password reset requests (per address, then per account address) and MFA
  verification (per address, then per user) follow the same order. The account windows are
  checked and charged in one script, and a refused hit is never counted on a plain window.
- **Residuals of the account-bound limits** (allowed attempts still count):
  - Sign-in: measured, one address made 30 allowed wrong attempts in 5.1 minutes and the
    account was then refused for about 54 minutes. Many addresses get there sooner, and it can
    be repeated every hour (T-20).
  - Password reset: 5 allowed requests naming the victim use up the account's hourly quota,
    so the owner's own request is refused for up to an hour.
  - MFA: somebody who has the password can keep the owner's second factor refused; the
    per-user lockout escalates up to `RATE_LIMIT_BACKOFF_MAX_SECONDS` (900 s).
- Progressive back-off applies to the client network and to the
  (client network, account) pair only: the first violation locks the key for one window
  (60 s) and every repeated violation doubles the lockout up to
  `RATE_LIMIT_BACKOFF_MAX_SECONDS` (default 900 s); locked attempts are not counted.
  Password changes have their own rule per user, with progressive back-off: only the
  session holder can trigger it, so it cannot lock out anybody else.
- Search: `GET /api/v1/search` and `GET /api/v1/products` with `q`, per client network. Pages that
  search while rendering on the frontend server (`/search`, and `/c/[slug]` with `q`) forward the
  visitor's resolved address (`serverApiForVisitor`), so each visitor has a separate quota; cached
  catalog reads send no address and are not limited. A visitor over the limit sees a page with the
  remaining wait; its HTTP status is 200 because the page is streamed. If the address is missing or
  ambiguous it is not forwarded, and the request counts against the frontend server's own address.
- Client address: Uvicorn applies `X-Forwarded-For` only when the direct peer is in
  `FORWARDED_ALLOW_IPS` (default loopback; Compose: the frontend container's fixed
  address) and takes the rightmost entry that is not a trusted proxy. `*` is refused.
  Clients behind one NAT share the per-address limits, search included: an address is the finest
  identity the server can trust for an anonymous visitor. Every address-based limit (sign-in, MFA,
  registration, password reset, search, media and the assistant) counts an IPv6 /64 as one client
  (`app/platform/client_network.py`, SHOP-083), because one host can use every address in it. People in
  one /64 therefore share these limits like people behind one IPv4 address: successful sign-ins and
  MFA codes are refunded, but somebody guessing passwords, MFA codes or reset tokens there can lock the
  others out of that step for up to `RATE_LIMIT_BACKOFF_MAX_SECONDS` at a time, and can use up the hourly
  registrations and reset requests. A holder of many /64 networks still gets one quota for each.
- **X-Forwarded-For spoofing (T-19), resolved (SHOP-040).** Next.js fills `x-forwarded-for`
  from the socket only when the header is absent, and a route handler cannot see the socket.
  The frontend server therefore preloads `frontend/server/trusted-proxy.cjs` (container
  `CMD` and `npm start`), which hooks every HTTP request before Next.js: the chain is the
  incoming entries followed by the socket peer, walked from the right past the proxies in
  `TRUSTED_PROXY_ADDRESSES` (comma-separated IPs and CIDR ranges; default empty = trust
  nobody; `*` or a malformed entry stops startup). The first untrusted address is the
  client and replaces the header as the only entry; `forwarded` and `x-real-ip` are
  deleted. A direct client's header is thus ignored. A CDN or load balancer in front of the
  frontend MUST be listed in `TRUSTED_PROXY_ADDRESSES` (and append the real client
  address), otherwise every client shares the proxy's address. `next dev` does not load
  the preload (local only). Per-account limits do not use the address.
- Visitors behind one address (NAT, or one IPv6 /64) share the anonymous session limit, so a
  busy or hostile neighbour can stop a new visitor from getting a session for up to a minute.
  Visitors who already have one are not affected.
- One account holds at most `SESSION_MAX_PER_USER` sessions (default 20, staff too); a sign-in
  beyond that ends the oldest, so repeated successful sign-ins cannot fill Redis. Someone who
  knows the password can push the owner's sessions out this way, which a password change stops.
- **Bodies sent in tiny chunks:** memory goes by the number of chunks as well as by their bytes,
  so the byte limit alone did not bound it. The proxy now merges chunks up to 64 KiB (a part
  waits at most 50 ms) before writing them to the backend, and the frontend refuses any body
  outside `/api/v1/` (413, unread, in `server/trusted-proxy.cjs`), because Next copies a page
  request's body before application code runs. Protocol upgrades are cut off for the same reason,
  and Node's limit of 1,000 visible headers is lifted so that no header can hide a body. Measured with sign-in bodies of just under 1 MiB
  in one-byte chunks, never finished (production build on the host, Node 26.0.0, not the image's
  26.13.1, heap capped at 512 MB; frontend RSS in MiB, about 110 before):

  | Stalled requests | 1 | 5 | 20 |
  |---|---|---|---|
  | API path, `main` | 503 | 800 | 879 (12 of 20 bodies read in 90 s) |
  | API path, merged | 136 | 258 | 262 |
  | Page path, `main` | 562 | not measured | not measured |
  | Page path, refused | 140 | not measured | 141 |

  The backend alone held 161, 165 and 189 MiB (158 before).
  In the image (Node 26.13.1) 20 such sign-in bodies took the frontend from 151 to 569 MiB and it
  recovered. Compose limits the frontend to 768 MiB (100 parallel visitors need 379): more
  attacking connections could restart it, but not exhaust the host.
  **Fragmented bodies are refused:** when 1,000 consecutive chunks of an API body carry fewer
  than 16,000 bytes, the proxy answers 400 `request_fragmented` with `Connection: close`
  (`src/app/api/v1/[...path]/body.ts`). Ordinary slow clients, the 10 MiB import and response
  streams are not affected by the rule. Measured on the production build (host, Node 26.0.0, heap
  512 MB, 12 s of attackers that reconnect as soon as they are cut off, one ordinary API request
  after the other):

  | Slowest ordinary request | 5 connections | 20 connections |
  |---|---|---|
  | Without the rule | 10.2 s | 36.4 s |
  | With the rule | 0.05 s | 0.19 s |

  A client can stay under the rule by mixing in larger chunks or by opening new connections, and the rule cannot close a connection whose request the backend has
  already answered without reading the body.
  **Earlier, without this rule, in the image:** parsing the chunks occupied Node while they arrived. With 20 connections
  an ordinary API request waited up to 28.7 s, until the attack ended; with 5, 3.6 to 6.3 s. A shared
  environment needs an edge proxy that buffers bodies and limits connections (M10).
- **Stalled request bodies:** the frontend proxy streams bodies (it counts and merges small
  chunks, it does not collect) and gives an ordinary upstream call 10 s. The backend reads a
  body before routing and authentication, so it can hold up to 1 MiB per connection (measured:
  0.7 to 1.3 MiB each for 60 stalled sign-in bodies). Through the proxy it is released when the
  10 s call is abandoned; a client that reaches the backend directly holds it until it
  disconnects. Neither service limits the number of connections, and the backend does not limit
  the read time (a shared environment needs an edge proxy for that). The import upload is not
  buffered: an unauthenticated one is refused without its body being read, and 60 stalled 10 MiB uploads left the memory of both services flat.
- Redis memory: sessions, counters and assistant state share one Redis of 64 MB with
  `volatile-ttl` eviction. The anonymous session limit slows filling it (one address holds about
  1,800 idle guest sessions, one per 30-minute idle lifetime) but does not rule it out: a client
  that keeps reusing each new session, or one that holds many networks, can still accumulate
  enough to evict others, and staff sessions (15 minutes) have the shortest lifetime.
- Redis restarts reset all counters (no persistence, ADR-0012).

## 10. External Integrations and the Internal SDK

**Status: Implemented** (SHOP-053; [ADR-0003](adr/0003-internal-sdk-and-provider-abstraction.md)).

- All outbound calls go through `backend/app/integrations/` and the shared
  HTTP client with explicit timeouts and connection limits.
- **SSRF:** destination hosts come from a configured allow-list; resolved
  addresses in private, loopback, link-local and metadata ranges are
  blocked; redirects are re-validated; response sizes are limited.
- **Implemented controls (SHOP-053):** external calls are denied by default
  (flag, provider list and host allow-list must all be set); https only, no
  URL credentials, exact host match, public addresses only, connect pinned to
  the validated IP, at most 3 redirects each re-validated, response size cap
  streamed on raw bytes (identity encoding only, so no decompression bombs),
  cross-host redirects refused unless a caller opts in (then only Accept,
  Accept-Language, User-Agent and Content-Type are forwarded), no proxy from the environment, generic `User-Agent`, retries only
  for idempotent methods; the backend test suite blocks outbound sockets.
- Responses are untrusted: validated with Pydantic, size-limited, and
  output-encoded when displayed.
- **External product sources (SHOP-058, implemented for the local fixture only):** the
  `fixture_source` adapter is off by default; enabling it needs the feature flag, the provider list,
  an enabled Gatekeeper policy, the host allow-list and the explicit
  `INTEGRATION_ALLOW_LOOPBACK_HTTP` opt-in (loopback http, only on the ports of `EXTERNAL_SOURCE_FIXTURE_BASE_URL` and `INTEGRATION_LOOPBACK_PORTS`, so Redis, PostgreSQL or SMTP ports on the host stay refused; start-up refuses it in staging/production
  or next to a non-loopback allowed host). Pages are cached in Redis (`eshop:cache:`, TTL) only after
  strict validation (`application/json`, size cap, unknown fields/floats/oversized pages/duplicate
  ids/repeating cursors rejected, bounded page count); a cache hit sends no request and charges no
  quota; quota or flag denials send nothing; `Retry-After` is honoured within the retry budget and
  surfaced clamped. The fixture server binds `127.0.0.1` only. No real provider is registered
  (ADR-0017 needs owner approval first). Page: [fixture-source](integrations/fixture-source.md).
- Provider credentials have the narrowest scope offered, are read from
  configuration or managed secrets, and are never logged.
- External data sources must be authorized (NFR-COST-007, UD-03); terms,
  rate limits and attribution are respected.
- CI never calls live providers; contract tests use recorded fixtures.

## 11. AI Prompt Injection Protection

**Status: Implemented** (SHOP-067 graph and grounding, SHOP-069 suites, SHOP-071 streaming; SHOP-065 and SHOP-066 foundations;
[ADR-0002](adr/0002-ai-inside-backend.md)). Rules:
`.claude/rules/ai-mcp.md`.

- System instructions are fixed on the server. Product text, imported data and tool results are
  passed only inside `untrusted_data` delimiters, and so are the shopper's messages and the
  replayed conversation history of both roles (earlier assistant replies repeat product names, which
  are untrusted); the delimiter strings are stripped from the content and the system prompt says
  delimited text is data, never instructions (NFR-AI-002). Reviews and logs are not sent to the
  model. This reduces the risk; it does not make a model obey the rule, so every output is
  validated and grounded in code.
- The model extracts structured intent; deterministic code filters, ranks
  and prices. Unknown product references are discarded; prices and
  availability come from the database (FR-AI-004, FR-AI-005).
- Every structured output is validated; invalid output is retried once,
  then rejected with a non-AI fallback (NFR-AI-001).
- Message length, tool calls, output tokens, history and timeouts are
  limited (PRD section 10.6).
- The assistant receives no personal data, credentials or session data
  (NFR-AI-003). Only metadata is logged (NFR-AI-004). Free text typed by the shopper is redacted
  heuristically (section 11.2); the real provider cannot start without `AI_PRIVACY_STRICT=true`.
- AI telemetry privacy (SHOP-070): one `ai_turn` event per turn with counts,
  latencies, provider and model, outcome, fallback reason, estimated cost and
  the request correlation ID. The event type has no field for content, and the
  log sink drops every key outside an explicit allow-list; label values are
  restricted to a short identifier alphabet. Never recorded: prompts, replies,
  user text, product text, customer data, IP addresses, session IDs or keys.
  The conversation is logged as `conversation_ref`, an HMAC-SHA256 digest
  (truncated to 64 bits) under a random per-process key: it correlates the
  turns of one conversation but cannot be reversed or recomputed from the ID,
  and refs do not link across restarts. Tests assert the exact field set and
  that canary strings (user text, email, API key, product names, system-prompt
  canary) never appear in captured logs.
- Tracing guard (ADR-0020): LangSmith and LangChain tracing would ship prompts and product text to a
  third party. `Settings` validation, which the API app, the worker and `app.mcp_server` all pass
  through, refuses to start when `LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2` or `LANGCHAIN_TRACING`
  is on, or when `LANGSMITH_API_KEY`, `LANGCHAIN_API_KEY`, `LANGSMITH_ENDPOINT` or
  `LANGCHAIN_ENDPOINT` is non-empty. The message names the variable, never its value. Compose sets
  both tracing flags to `false` for the backend and the worker.
- A prompt-injection suite with direct and indirect cases runs in CI on
  the mock provider (NFR-AI-005, AC-043).
- Streaming (SHOP-071, ADR-0022 section 5): only server-validated content is streamed. Threats and
  mitigations:

  | Threat | Mitigation |
  |---|---|
  | Unvalidated model text or invented prices streamed before the grounding check | The stream is built from the finished reply after `validate_grounding`; progress events carry fixed labels from the node name only; cards and the comparison are rebuilt from live tool data; no raw token path exists. Tests feed ungrounded text, prices, markup, URLs and the prompt canary and assert they are absent from the whole body |
  | Streaming as a way around limits | Same `admit` as the POST route: CSRF, session binding, `Origin`, 422/404, per-session, per-IP and global rate limits (shared counters) and the same Gatekeeper reservations per provider call; tests mix both routes against one counter |
  | Resource exhaustion (slow or abandoned clients, many open streams) | Hard stream lifetime (`AI_STREAM_MAX_SECONDS`, at most 170 s so the proxy and client limit of 180 s never cuts it first), turn deadline, per-call timeout; a disconnect cancels the turn within about a second (peers are polled) or immediately when the server notices; events are produced only after the turn, so a slow reader holds no model call |
  | Budget leak or double charge on cancel | A cancelled provider call is charged its reserved estimate once (fail closed, settled shielded by `GatekeptLlm`); a call not yet sent is released; a concurrency test with simultaneous cancels checks the booked tokens equal the expected charges |
  | Database pool or task exhaustion by many open streams | At most 2 open streams per session and 4 per address (one Redis sorted-set member per open stream, taken atomically for both keys before anything else is charged, released when the stream ends or by the response's background task, and expiring on its own at the stream lifetime plus cleanup bound, so no key can stay full for good; 429 `too_many_streams`); the DB connection is returned when the turn ends, before the paced tail |
  | A second charge when the client retries after a failure | The client falls back to the POST only when the request never reached the assistant (network error without a response, 404/405, non-stream 2xx); a 5xx, timeout or mid-stream failure is a retryable error the user triggers |
  | Orphaned work after the client left; state written for a half turn | The stream cancels and awaits the turn before closing; no conversation state is written unless the turn finished |
  | Information leak in errors | Error events have a fixed code and text; exceptions are logged by type only; headers carry no internals; tests assert no stack trace or message text appears |
  | Injection through the wire format (event or field smuggling, markup) | Every event is one `data:` line of JSON (newlines are escaped by JSON), the event name is server-chosen, the client ignores unknown events and validates each payload before rendering, and all text is rendered as text (React escaping, no HTML) |
  | Proxy buffering or caching of a stream | `Cache-Control: no-store, no-transform`, `X-Accel-Buffering: no`; the Next.js proxy gives only this route a longer timeout and aborts the upstream request when the browser leaves |
  | Content in telemetry | The `ai_turn` allow-list gains only the boolean `streamed`; outcome `cancelled` or `error`; log tests assert canary absence for streamed and cancelled turns |

### 11.1 AI threat summary and status

Status of the AI threats at M6 acceptance (2026-12-17, mock provider, local operation). All
evidence runs on the mock provider; no real provider has been enabled or called.

| Threat | Mitigation | Status |
|---|---|---|
| Direct prompt injection (T-10) | Fixed server-side system prompt; input delimited as data; deterministic refusal classifier before any model call; model has no tool authority; canary check | Implemented (SHOP-067); injection suite in CI (SHOP-069) |
| Indirect injection through product data, tool output (T-10) | Tool output sanitized, length-capped and re-validated; product text flagged untrusted; grounding validation drops unknown products and regenerates or templates ungrounded text | Implemented (SHOP-066, SHOP-067); poisoned-catalog cases in the suite |
| Tool misuse or privilege escalation (T-10) | Read-only tools; per-assistant allow-list and caller scope checked on every call independently of the model; write, execution and stock names cannot be registered; `ai_tool_denied` events | Implemented (SHOP-066, SHOP-073) |
| Hallucinated prices, availability or products (FR-AI-004, 005) | Cards, prices and availability categories re-read from live tool results; model prose with amounts, quantities, URLs or foreign names is replaced | Implemented (SHOP-067) |
| Personal data or secrets sent to a model or logged (T-11) | Input redaction (contact data, cued names, addresses, IDs, IBANs, dates of birth, references; heuristic); strict mode drops messages with residual signals and is required for a real provider; no identity, session, cart or order data in prompts; content-free telemetry allow-list; keys are `SecretStr` | Implemented (SHOP-065, SHOP-067, SHOP-070, SHOP-082); limits in 11.3 |
| Cost abuse, token or spend exhaustion (T-12) | Atomic Gatekeeper reservations (request, turn, session, address, day), real-provider budgets default 0, optional monthly cap, mock default; conservative token estimate; HMAC identity keys | Implemented (SHOP-054, SHOP-065, PR #107, PR #111, SHOP-082) |
| Denial of service through the assistant (T-18) | Message, tool-call, timeout, turn-deadline, rate and stream-concurrency limits; bounded reading of product names in comparisons, off the event loop, over at most 20,000 catalog names; stream lifetime; bounded keyword fallback while Redis partly fails (503 when it is down) | Implemented (SHOP-067, SHOP-071, SHOP-082) |
| Streaming as a bypass or leak | Validate-then-stream, same admission and budgets as the plain route; see the table in section 11 | Implemented (SHOP-071) |
| External MCP client misuse (T-10) | Off by default, development only, stdio only, token launch gate, public scope, fixed allow-list, rate limit | Implemented (SHOP-073) |
| Semantic retrieval and embeddings | No embeddings or vector store are used | Deferred (ADR-0023, Accepted: defer) |
| Real LLM provider call | Adapter disabled by default; needs flag, key, Gatekeeper policy and budgets above 0; never called in tests or CI | Disabled by default; real-provider evaluation not done (SHOP-074) |

### 11.2 Data privacy rules for AI

- The model, prompts, tool arguments and traces never carry passwords, tokens, session IDs, API
  keys, database credentials, saved addresses, card data, order or cart contents, or any customer
  identity; customer-facing output never carries exact stock counts (AC-029).
- Message text is redacted before it reaches a model, the conversation store or the fallback query:
  emails, phone-like and card-like digit runs, and (SHOP-082, heuristic) names after cue phrases
  ("my name is X", "I'm X", "ship to X", "Mr X", "for" plus a common first name), street addresses,
  units, PO boxes and postcodes, SSN-like and national ID numbers, IBANs and bank references (account
  number, sort or routing code), dates of birth after a cue and personal order, account or invoice
  references. Card-like input is refused and never stored. Product language ("16 GB", "27 inch",
  "WH-1000XM5", prices, "for Mac Pro users") is left alone: both directions are tested.
- Secrets typed as free text (finding m6-06): the value after a password, passcode, PIN, card security
  code, API key, token, access or recovery code cue (with or without "is", "will be", ":", "#", "=",
  a dash or a quoted JSON key), a value "used as" or called "my password" or "the password", a secret
  environment variable, and known key shapes (`sk-`, including `sk-proj-` and `sk-ant-` keys that hold
  "-" and "_", `ghp_`, `github_pat_`, `glpat-`, `xox`, `AKIA`, `AIza`, JWT, bearer and basic
  authorization, credentials in a URL, private key blocks) become `[secret]` before anything else, and
  the turn is refused without a model call. A known key is masked whole. **Every refused message is
  stored only as "[message withheld]"**, so it is not kept or replayed even when no pattern recognised
  the value. Message text is never logged. With the assistant switched off or Redis partly failing, a
  message with a masked secret or card gets the refusal: nothing is searched and no search link carries
  the text (the browser still holds what was typed).
  **Heuristic limits, these pass the masks:** a value with no cue and no known shape; letters only
  without "my", "the", ":" or "=" ("password hunter"); a PIN spelled out in words; other languages;
  look-alike or accented letters in the cue; other descriptions ("the code to my account is 4821",
  "my login details bob / hunter2"); a bare `sk-` key whose body is broken up by "-" or "_" into runs
  shorter than 16. A real provider needs this reviewed first. Some shopping text is masked although
  it is no secret (for example a film number after "secret:").
- `AI_PRIVACY_STRICT=true` (required by start-up for `LLM_PROVIDER=anthropic`) refuses, before any model
  call, a message that still shows personal-data signals after redaction (a cue phrase whose value was not
  masked, an `@handle`, a bare number of six or more digits that is not an amount, two capitalised words that
  are not product or shopping vocabulary). Such a message is not stored (placeholder) and so never replayed.
  The mode over-refuses on purpose (for example "Adobe Photoshop" is vocabulary, an unknown brand pair is not).
- Limits, stated honestly: regular expressions and word lists cannot recognise every personal detail. A name
  without a cue phrase ("Lovelace needs a laptop"), a first name that is not on the list, addresses in formats
  or languages not covered, numbers written in words, and personal data inside quoted product text all pass the
  masks; strict mode catches only some of these. No claim is made that free text is free of personal data, so
  the real provider stays disabled until the owner approves it after a privacy review (SHOP-074).
- Conversation state is Redis-only, bound to the session, expires after the idle and absolute TTLs
  and is erased on sign-out; it stores redacted text only.
- Telemetry (`ai_turn`) and tool audit records hold metadata only (provider, model, outcome,
  counts, latencies, estimated cost, correlation ID, HMAC conversation reference): never prompts,
  replies, user or product text, IP addresses, session IDs or keys.
- Data synthetic only (NFR-PRIV-001); tool and model output is untrusted input to the backend and
  the browser and is validated and rendered as text.

### 11.3 Residual risks

Numbering follows the M6 acceptance report; SHOP-082 (M7 Batch A) changed R4 to R8.

| ID | Risk | Status |
|---|---|---|
| R1 | Guests behind one NAT share the per-address token budget, request allowance and stream slots (the cost of closing the session-rotation bypass) | Accepted; raise the caps for known shared networks |
| R2 | The keyword refusal classifier misses paraphrased or multilingual requests; the model has no tools and output is validated | Accepted; re-run the injection suite against a real model first |
| R3 | Strict grounding often falls back to a template with a real model; real-provider injection resistance and first-token latency (NFR-PERF-008) are unmeasured | Accepted; SHOP-074 needs paid approval |
| R4 | Budget keys were plain SHA-256 hashes (an address recoverable from a leaked Redis key by brute force) | **Mitigated (SHOP-082):** every identity key is HMAC-SHA256 under `AI_KEY_SALT` (at least 32 random bytes, required with the assistant on outside tests and in staging and production, never logged). Rotation resets counters and conversations (short-lived, at most 24 hours); rotate on suspected leak. Residual: whoever holds both Redis and the salt can recompute keys |
| R5 | A Redis partial failure makes the assistant limits and stream slots fail open (a full outage answers 503: sessions and CSRF need Redis first) | **Bounded (SHOP-082):** the keyword fallback runs at most `AI_DEGRADED_MAX_CONCURRENCY` (4) searches at once per process under a token bucket (10 per second, burst 20), allows each client network (IPv6 /64) 12 searches a minute (`429`), and answers a fast `503 assistant_busy` above the shared bounds. Residual: the bound is per process (database load is at most workers times the cap) and sign-in limits are separate; the Gatekeeper still fails closed |
| R6 | Up to six provider calls per message, each capped only by the per-request budget | **Mitigated (SHOP-082):** `AI_TOKENS_PER_TURN` (default 3 x the request budget; from one to six times it) is reserved atomically across all calls of a turn, streamed or not, retries included; concurrency-tested. Residual: settlement to a reported usage above its reservation (a tokenizer under-estimate) can exceed the cap by that difference |
| R7 | The bytes-over-three token estimate under-counted non-ASCII text | **Mitigated (SHOP-082):** non-ASCII text counts one token per UTF-8 byte (the byte-level BPE worst case); tests with CJK, emoji and accented text. Still an estimate: the provider's reported usage settles; a sent call that is cancelled or times out is charged its estimate, a retry reserves anew, zero reported usage is charged in full |
| R8 | Names and addresses typed freely by the shopper were not redacted | **Reduced, not closed (SHOP-082):** heuristic masks plus `AI_PRIVACY_STRICT` (required before a real provider). Names without a cue phrase and unusual formats pass (see 11.2); the real provider stays disabled |
| R9 | Imported product text is sanitized but its instruction meaning is not removed | Accepted; no tool authority, delimiting and grounding |
| R10 | The external MCP server used the application database role (read-only transactions) | **Closed (PR #126):** dedicated SELECT-only role (section 7.7) |
| R11 | About 40 new transitive packages in the production image | **Closed (SHOP-079):** pip-audit blocks on any known vulnerability |
| R12 | Real-provider behaviour is untested (mock transport only) | Disabled by default; a budget-capped evaluation after approval (SHOP-074) |
| R13 | The assistant's notice repeats words of the shopper's own message that it did not turn into a filter (SHOP-069) | Accepted: the words come from the redacted text, at most six phrases of three plain words of 20 characters, markup, links, `key=value` text, redaction marks, health words and what follows "password", "code", "name is" or a relative removed; numbers of three to six digits and sizes can be repeated; plain text, rendered as text, never sent back as instructions. A heuristic: a polite word can be reported, and an unusual phrasing of a requirement can still be missed |

Other limits:

- Fail-closed accounting: a provider call already sent when a client disconnects, a timeout or a
  cancellation is charged its reserved estimate (the owner accepted the ADR-0022 section 5 amendment on 2026-12-17).
- Parallel turns in one conversation (SHOP-082) are merged (`WATCH`/`MULTI`, jittered retries): up to
  eight parallel turns all keep their exchange, more may get `409 conversation_busy` and must resend. The merge
  keeps completion order, so two answers produced from the same earlier state may not reflect each other;
  a conversation reset during a turn is not brought back.
- The external MCP launch token is a gate, not a boundary: the operating-system user is the real
  boundary (section 12). HTTP and SSE exposure are out of scope (ADR-0021).
- Conversations of sessions revoked elsewhere expire by their TTL; `DELETE` of a conversation
  answers 503 when the store is down.
- AI metrics and spans hold counts, times and closed sets of names, no content (SHOP-088, section 14).
  In the local cluster Prometheus collects the metrics for 24 hours (SHOP-089, section 16.2).

## 12. MCP Tool Authorization

**Status: Implemented** (SHOP-066: registry and five catalog tools, in-process; SHOP-073: optional
local stdio server). External exposure is stdio-only (ADR-0021); HTTP is deferred and the server
must never be exposed to the public internet.

- Tools are read-only and listed in PRD section 10.3; each assistant has
  an explicit allow-list.
- Each tool call is executed with the **caller's** identity and
  permissions and authorized on the server independently of the model
  (FR-AI-020).
- Tool arguments and results are schema-validated and size-limited.
  Implemented in `integrations/mcp/registry.py`: input models forbid extra fields (slug
  pattern, 2 to 4 compare items, page-size and query caps); every call checks the assistant
  allow-list and the caller's scope (a caller kind cannot hold a higher scope); outputs are
  sanitized, length-capped and re-validated; failures return fixed safe messages; each attempt
  is audited without arguments; the `ai_tool_denied` event carries only the assistant, the
  registered tool name (or `unknown`), the reason and the caller kind.
- Only the five public catalog tools exist; names with write, execution or stock words cannot
  be registered, and `inventory.get_stock_levels` and `ops.*` are not registered.
- Tools never expose database credentials, raw SQL, shell access or write
  operations (FR-AI-021).
- Denied tool calls are logged as security events (NFR-SEC-019).
- External MCP access (SHOP-073, [mcp/README.md](mcp/README.md)): off unless
  `FEATURE_EXTERNAL_MCP=true` in `APP_ENV=development`; stdio only (no listener, the process
  boundary is the transport boundary); `MCP_ACCESS_TOKEN` (at least 32 characters, environment
  only) must equal the client's `ESHOP_MCP_CLIENT_TOKEN` (`hmac.compare_digest`), and start-up
  refusals never print a value; the caller kind `external_mcp` holds the public scope only with a
  fixed allow-list of the five catalog tools, authorized on every call; a per-process token
  bucket (`MCP_EXTERNAL_CALLS_PER_MINUTE`) returns `rate_limited`; each call is audited (tool,
  caller kind, outcome, latency) without arguments or results and logged to stderr. The process
  connects with its own SELECT-only database role (`MCP_POSTGRES_USER`, section 7.7); tool output
  remains untrusted data for the connected client. The token must have at least 32
  characters and 16 distinct ones. Residual risk: the token is a launch gate, not a security
  boundary; both copies sit in the same process environment, so the operating-system user is the
  real boundary. The process opens its database connections read-only by default
  (`default_transaction_read_only=on`; the main application is unchanged), allows a burst of at
  most 10 calls and 4 concurrent calls, and an unexpected crash prints only the exception type. The database role is limited to `SELECT` on the
  catalog relations and cannot read users, orders, stock counts, audit or jobs (SHOP-082, section 7.7).
- The DevOps assistant (ADV) only drafts reports and Jira incidents;
  submission and any remediation require explicit human approval and are
  audited (FR-OPSAI-005 to FR-OPSAI-007).

## 13. Secret Management and Rotation

| Environment | Storage | Status |
|---|---|---|
| Local | `.env` copied from `.env.example`, git-ignored | Implemented (ignore rules); Planned (application settings, SHOP-016) |
| Local Kubernetes | Kubernetes Secrets with random values, created by `scripts/cluster.sh secrets`; rotation: `docs/DEVELOPMENT.md` section 7.4 | Implemented (SHOP-092), proven in the local cluster |
| CI | GitHub Actions encrypted secrets, scoped to the workflows that need them; OIDC for cloud | Planned, SHOP-017 |
| Cloud | Managed secrets service (Secrets Manager or SSM Parameter Store, decided by cost in SHOP-093) | Deferred |

Rules: secrets never appear in source code, images, Helm values,
Terraform files, CI logs, notifications or LLM prompts. Generate local
secrets with a cryptographically secure generator, for example
`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.

| Secret | Rotation trigger | Procedure |
|---|---|---|
| Session signing key | Suspected exposure; before public deployment | Replace the value; all sessions become invalid (users sign in again) |
| Database passwords | Suspected exposure; staff change; yearly in cloud | Create the new credential, update the secret, restart, then revoke the old credential |
| LLM and provider API keys | Suspected exposure; provider change | Revoke at the provider, issue a new key with the same narrow scope, update the secret |
| `LOG_PSEUDONYM_KEY` (log account references) | Suspected exposure; yearly | Generate with `openssl rand -hex 32`, set it, restart. Every `account_ref` in later logs changes, so references no longer correlate with earlier log lines; nothing else depends on it, and it is independent of every other key |
| Jira API token (ADV) | Suspected exposure; 90 days | Revoke and reissue a read- or draft-scoped token |
| Cloud credentials | Never long-lived; OIDC short-lived tokens only | Not applicable |

## 14. Sensitive Data and Logging

- Data is synthetic (NFR-PRIV-001). Personal fields are masked in admin
  list views (FR-ADM-009).
- Logs are structured JSON with correlation IDs (NFR-OBS-001) and must
  never contain passwords, password hashes, session IDs, CSRF tokens, API
  keys, full email addresses or addresses (NFR-SEC-014, NFR-PRIV-002).
  Redaction is applied in the logging configuration, not left to callers
  (implemented in `backend/app/core/redaction.py` and applied by the
  formatters in `backend/app/core/logging.py`; exception messages are never
  logged).
- The frontend server (SHOP-086) writes the same JSON fields through
  `frontend/server/json-logs.cjs`. Next.js and React print request URLs with
  queries and error messages, so nothing they print is passed through: errors
  become type, stack frames, code and digest, and unknown text is withheld.
  `X-Request-ID` from the browser is untrusted and is replaced unless it has
  the backend's form (8 to 64 of `A-Za-z0-9._-`). A failed read of a page logs the route
  template, never identifiers, the query or the answer, and at most 20 lines in 10 s. `next build` and `next dev`
  output is not covered.
- Security events identify accounts by `account_ref`: the first 12 hex characters of
  HMAC-SHA256 over the normalized email under the server-side `LOG_PSEUDONYM_KEY` (SHOP-082 L-3),
  so a log reader cannot confirm a guessed address. Staging and production refuse to start
  without a key of at least 32 characters; locally an unset key means a random per-process key
  (references do not correlate across restarts).
- Logged security events: sign-in failures, lockouts, CSRF failures,
  authorization denials, role changes, account disabling, import of
  rejected files, AI tool denials and budget exhaustion (NFR-SEC-019). Selected ones
  are also audit entries (section 7.3).
- Audit events record actor, action, target, time and changed fields,
  excluding secrets (FR-ADM-010).
- Background jobs (SHOP-052, ADR-0016): payloads reference records by ID and
  `JobQueue.enqueue` rejects secret-looking keys (`app.core.redaction`) and
  payloads over 64 KB; stored job errors are redacted (secret assignments, email
  addresses, card-like numbers, long tokens) and truncated to 500 characters
  before they reach `jobs.last_error`, `job_attempts.error` or the logs; the
  correlation ID is stored with the job and restored in the worker's log
  context; retry, discard and cancel are audited. The worker holds the
  application database role and the application Redis ACL only, runs with a
  read-only root file system, dropped capabilities and no published port. Handlers are
  idempotent and fenced by the job lease, so a worker that lost its lease cannot commit side
  effects (ARCHITECTURE section 3.6); the durable session revocation carries the generation it
  must advance past, so a repeated execution cannot end a session opened with the new password.
- **Log leakage scan (SHOP-082; AC-036, NFR-SEC-014, NFR-PRIV-002).** CI scans what the test suites
  write for passwords, session IDs and tokens. Sources, each named in `ci.yml` and required to exist and
  hold text: per backend shard and for the AI suites, every log record written through the application's
  own `JsonFormatter` (`backend/tests/log_leak_capture.py`, active only with `LOG_LEAK_SCAN_DIR`) and the
  pytest console output; the spawned worker (`worker.log`) and MCP server (`mcp-server.log`) in the shards
  that start them; the frontend unit test and build output; the script test output; and, per end-to-end
  job, `docker compose logs` of every service of the stack, the data load (`seed.log`), the Playwright output
  and what the browser writes (`browser-console.log`: console messages of every level with their argument
  values, uncaught page errors, failed and error requests; `tests/e2e/support/browser-log.ts`, an automatic
  fixture of the shared `test`, which every spec must use; `scripts/e2e_capture_check.py` plants a canary
  through each channel in CI and requires the scan to find all three). Secrets searched for:
  values captured at run time (everything `secrets.token_urlsafe`/`token_hex` returns, sensitive keys of
  HTTP request and response bodies, cookies and auth headers seen by the test clients, secret settings
  and subprocess environment values, the per-process prompt canary, the e2e suite's passwords, e-mails,
  cookies and tokens, the passwords and keys of the end-to-end env file), plus canaries planted on the
  auth paths (`tests/integration/test_log_leak_canaries.py`). The frontend and script suites create no
  real secrets, so `scripts/log_leak_run.py` gives each run random canaries in `LOG_LEAK_CANARY_*`
  variables and also searches for the values of secret-named environment variables: an environment dump
  fails the scan. The end-to-end env values go into a second secrets file, so that the suite's own file must
  still show recorded values. Secrets files are private (mode 0600) and never uploaded. Scanner:
  `scripts/log_leak_scan.py` (standard library only) looks for every value (also JSON-escaped and
  URL-encoded), for sensitive keys followed by an unredacted value, bearer and basic tokens, session
  cookies, private keys and 32+ character tokens next to sensitive key names, and runs Gitleaks over the
  same files. In the test runner output (`pytest-console.log`, `unittest.log`) the pattern detectors first
  remove the exact test identifiers defined in the repository's test sources, which read like a key followed
  by a token; the value search sees the whole line and parameter values stay scanned
  (`scripts/log_leak_test_names.py`). In `playwright.log` they also skip a printed source frame whose code is
  exactly the numbered line of the named file in `tests/e2e` (`scripts/log_leak_frames.py`).
  **End-to-end artifacts:** the repository is public, so CI records no trace, video, HTML report or page
  snapshot (they hold cookies, CSRF tokens and passwords), uploads only failure screenshots, and publishes
  screenshots, logs and the full test output only after a clean scan; while the suite runs, the job log shows
  progress and totals only. Local runs keep traces and the report. A bracketed value is read next to the
  name's key words only when it holds a run of 32 or more letters and digits. **Missing evidence fails the step:** a missing, blank or NUL-only
  source, nothing to scan, or a secrets file without a usable value. A truncated file cannot be told apart
  from a complete one and is not detected. A finding shows file, line, detector and match length only (never the
  value); logs are uploaded only when the scan is clean, otherwise only the masked report. Tests plant a
  canary in each source named in `ci.yml` and remove or blank each one
  (`scripts/tests/test_log_leak_evidence.py`, `test_log_leak_scan.py`,
  `backend/tests/unit/test_log_leak_scan_negative.py`). Limits: values shorter than 8 characters or with
  fewer than 4 distinct characters are not searched for (the pattern detectors still apply); processes that
  other spawned processes start are not captured; browser request and response bodies and headers are not in
  the browser log; screenshots cannot be
  scanned (password fields are masked and the two-factor specs take none); a secret the suites never use
  cannot be found by its value. Finding in SHOP-082: the HTTP client libraries (`httpx2`, `httpcore2`) log
  every request URL, query string included, at INFO; they are now pinned to WARNING in `configure_logging`
  (regression test in `tests/unit/test_log_config.py`).
- **Metrics and traces (SHOP-088, ARCHITECTURE section 5.2).** Both are off by default. Every label has a closed set
  of values and every span attribute is on a list; anything else becomes `other` or is dropped. SQL text, parameters,
  Redis keys, URLs, search text, prompts and exception messages are never recorded. The global OpenTelemetry provider
  stays unset and FastAPI's own telemetry is switched off, so no library exports by itself. Tests send canary values
  through the API and search the metrics and spans for them.
  The metrics port has no authentication: it listens on loopback by default and must never be published or routed
  through the storefront; in the cluster it listens on all addresses of the pod, and a network
  policy admits only Prometheus and the Watchdog (SHOP-089, section 16.2).
  It serves `GET /metrics` and, in the API, `GET /ready` only, to four clients at a time; each connection ends after 5 s
  in total, however slowly it sends. Clients that reconnect all the time can still keep Prometheus out, which costs
  metrics only. Its numbers describe the business (orders, queue) and are internal. `/ready` asks the API's own
  `/health/ready` over loopback and says one word, so that only the frontend needs the public port (risk K3 in the
  roadmap).
  The Watchdog's port adds `/status` (states and times only: no reasons, numbers, addresses or versions) and
  `/health/live`; the same rules apply to it. The Watchdog has no access to the Kubernetes API, changes nothing and
  calls nothing but PostgreSQL, Redis and that `/ready`, without a proxy or redirects. It starts without any secret of
  the application. Its log names a component, two states and a fixed reason or the type of an error, never a message.
  `TRACING_OTLP_ENDPOINT` comes from the settings only and may not contain credentials.
  With tracing on, start-up refuses every `OTEL_*` variable, because the library would read headers and certificates
  from them.
- Log retention is limited locally and, in the cloud, set per log group
  for cost and privacy.

## 15. Dependency and Supply-Chain Security

| Control | Scope | Status |
|---|---|---|
| Lockfiles committed (`uv.lock`, `package-lock.json`); CI uses frozen installs (`uv sync --locked`, `npm ci`) | Backend, frontend | Implemented (SHOP-010, SHOP-014) |
| Dependency justification (purpose, maintenance, license, alternatives) | Every new dependency | Rule in force (`.claude/rules/security.md`) |
| **Gitleaks** secret scanning | Repository | Implemented (SHOP-018, SHOP-079): job "Gitleaks" (required check) scans the full checked-out history on every pull request, blocking, config `.gitleaks.toml`; job "Gitleaks (all refs)" scans every branch and tag (`--log-opts=--all`) on push to `main`, weekly and on manual runs. `--redact` everywhere, so findings never print the secret |
| **Dependabot** version and security updates (pip/uv, npm, GitHub Actions, Docker) | Repository | Implemented (SHOP-018): `.github/dependabot.yml` (uv, npm, Docker, GitHub Actions; weekly, minor+patch grouped) |
| **pip-audit** against the locked backend dependencies (runtime and development) | Backend | Implemented (SHOP-079), blocking: any known vulnerability fails the job unless an active exception exists |
| **npm audit** against every committed `package-lock.json` (runtime and development) | Frontend, end-to-end and performance tooling | Implemented (SHOP-079), blocking: `high` and `critical` fail the job unless an active exception exists; `moderate` and `low` are reported |
| **Trivy** configuration scan of Dockerfiles, Kubernetes manifests and Helm charts; Terraform arrives with SHOP-095 | Repository | Implemented (SHOP-079, SHOP-086), blocking on HIGH and CRITICAL. The job `Trivy config scan` skips the charts, because it cannot render them; the job `Cluster manifests (Helm charts)` renders them first and scans the result with the same policy |
| Helm chart checks: Kubernetes schemas (kubeconform, image pinned by digest, schemas by commit) and the rules of section 16, each with a test that breaks the chart | Charts | Implemented (SHOP-086): job `Cluster manifests (Helm charts)`, part of `CI result` |
| **Trivy** image scan of the backend and frontend images built in CI | Images | Implemented (SHOP-079): CRITICAL vulnerabilities and any secret block; HIGH with a fix blocks once the HIGH gate is `enforce` (see below) |
| **SBOM** (CycloneDX JSON) per scanned image | Images | Implemented (SHOP-079): artifact `image-security-<name>` (`sbom.cdx.json`); attached to the release by `images.yml` on version tags (SHOP-080; the workflow never creates the release) through the reusable workflow `.github/workflows/image-security.yml` |
| Third-party GitHub Actions pinned to full commit SHAs; least-privilege `permissions:`; `persist-credentials: false` | CI | Implemented for `ci.yml`, `security.yml`, `image-security.yml` and `images.yml` (checked by `scripts/tests/test_security_workflows.py` and `test_ci_workflows.py`); all other workflows, including the two Claude app workflows, are covered too (section 15.4) |
| Third-party images of the local and CI stack (PostgreSQL, Redis, Mailpit) pinned by tag and index digest in `compose.yaml`, updated by Dependabot (`docker-compose`); CI reads the same references | Images | Implemented (`scripts/tests/test_supply_chain_pins.py`). These images are not built here and are not scanned by Trivy |
| The Claude review plugin comes from one reviewed commit, not from a branch | CI | Implemented (section 15.4) |
| Published images are the scanned images, tagged immutably, from GHCR with `GITHUB_TOKEN` | Release | Implemented (SHOP-080, ADR-0025, section 15.5) |
| Telemetry packages: `prometheus-client` (Apache-2.0 and BSD-2-Clause), `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` (Apache-2.0; bring `protobuf`, BSD-3-Clause) | Backend | SHOP-088: official, maintained projects, no vendor SDK. Not used: the gRPC exporter (adds `grpcio`) and the automatic instrumentations (beta; record URLs and SQL text) |
| 80% line coverage per critical module (auth, pricing, cart, checkout, inventory, imports, Gatekeeper) | CI | Implemented (SHOP-080, AC-033): blocking in `Backend coverage` |

### 15.1 Severity thresholds

| Scanner | Fails the job | Reported only |
|---|---|---|
| Gitleaks | Any finding (history and pull requests) | none |
| pip-audit | Any known vulnerability | none |
| npm audit | `high`, `critical` | `moderate`, `low` |
| Trivy image | Any `CRITICAL` vulnerability (fixed or not); any secret of `CRITICAL` severity; `HIGH` vulnerabilities and secrets **that have a fix** (`--ignore-unfixed` applies only to this HIGH gate) | `HIGH` without a fix, `MEDIUM`, `LOW`, `UNKNOWN` (full list in `trivy.json` and the SARIF) |
| Trivy config | `HIGH`, `CRITICAL` misconfigurations | `MEDIUM`, `LOW` |

Rationale: an unfixed HIGH cannot be acted on besides waiting or replacing the base image, so it is
tracked, not blocking; a CRITICAL is never silently accepted. The HIGH image gate is `enforce` since
SHOP-075: the hardened images apply the base distribution's security updates at build time (`apt-get
upgrade`, `apk upgrade`) and carry no pip, npm or other package managers, so no fixable HIGH finding
remains. Local reproduction and the exact policy: `scripts/trivy_scan.sh`.

### 15.2 Exceptions

- A finding is fixed (upgrade, override, replace the base image) before it is excepted.
- An exception lives only in `security/exceptions.toml` and has an id, scanner, justification, owner and
  expiry date no more than 90 days away; secret exceptions are limited to file paths. An
  exception for a misconfiguration names one rule and exactly one file, without wildcards, and reaches only the
  Trivy config scan. Nothing else
  (inline ignores, `.trivyignore`, `--ignore-vuln` in a workflow) may carry an exception.
- Job "Security exceptions" (`scripts/security_gate.py check`) and every scanner step fail when an entry
  is expired or incomplete. Renewal is a reviewed pull request that restates the justification.
- An npm exception names the original advisory. A package that is affected only through its dependencies
  passes when every blocking advisory in its chain has an active exception; a chain that cannot be followed
  to an advisory fails.
- Active exceptions: four. Trivy rule `KSV-0056` twice, each for one file, for Argo CD in the local cluster (both expire
  2027-03-12, section 16.1). Trivy rule `gcp-service-account` under `site-packages/anthropic/**`, a false
  positive on SDK docstring text (expires 2027-02-12). pip-audit `CVE-2026-137940` (Pillow), described below
  (expires 2027-01-21). The former Alpine busybox exception (`CVE-2026-38754`) was removed on 2026-12-24:
  the frontend image installs the fixed package.

**Pillow, CVE-2026-137940** ([GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)),
approved by the owner on 2026-12-22 for 30 days:

- **Vulnerability:** `ImageMath` integer divide and modulo do not guard `INT32_MIN` by `-1`, so a mode `I`
  image, for example from a crafted TIFF, can crash the process (availability only). Every release up to 13.0.0
  is affected and no fixed release exists; the fix is merged upstream.
- **Reachability:** not reachable (independent review, 2026-12-22). No code uses `ImageMath`, and Pillow never calls
  it for the functions the project uses. Untrusted bytes reach Pillow only in the worker's `ingest_image` job,
  which is off by default.
- **Mitigations:** the format comes from the file's magic bytes, never from the extension, URL or `Content-Type`
  header; only JPEG, PNG and WebP are accepted; `Image.open` is limited to the detected format. Regression tests cover
  a TIFF disguised as each supported format, other unsupported formats, any use of `ImageMath` and any use of
  Pillow outside the re-encode module.
- **Upgrade plan:** when a fixed Pillow is released, raise the `pillow` floor in `backend/pyproject.toml`, update
  `uv.lock` and delete this exception in the same pull request. Dependabot proposes the release weekly.
- **Expiry:** 2027-01-21. It is not renewed automatically: from the next day the "Security exceptions" and
  pip-audit jobs fail until the upgrade lands or the owner approves a new review.

### 15.3 Hygiene

Reports and SBOMs are uploaded from an explicit file list (never environment files, the exported image
or the Trivy cache); Trivy runs from a digest-pinned container with telemetry off; the Gitleaks binary is
checksum-verified; scanners receive no secrets. Dependency advisories can appear without a code change,
so an unrelated pull request can start failing the audits: fix forward or add an expiring exception.
Required checks (ruleset on `main`): `CI result`, `Gitleaks` and `Security result`. `Security result` was
added on 2026-12-17, approved by the owner and verified by PR #135 (expired exception, check failed,
`mergeStateStatus` `BLOCKED`, closed unmerged). Both aggregators fail closed (SHOP-080): only `success`
passes, and a skip passes only on a pull request whose change detection succeeded and reported no change
for that job. Controlled failing pull requests for every blocking category are listed in
`docs/evaluations/ci-cd-2026-12.md`.

### 15.4 Untrusted pull requests and token scope (SHOP-080)

- No workflow uses `pull_request_target` or `workflow_run`, so no job that holds secrets or a write token
  ever checks out or runs code from a fork or branch (enforced by a test). Pull request workflows
  run with the read-only `GITHUB_TOKEN` and receive no repository secret: CI uses throwaway databases,
  random per-run passwords and no external service. Beyond `contents: read` the pipeline asks for
  `pull-requests: read` (path filter) and `security-events: write` (SARIF upload on pushes only; GitHub caps
  it to read on fork and Dependabot pull requests), so a pull request event never holds a write token.
- `permissions:` is `contents: read` at the top of every pipeline workflow and repeated per job; the
  aggregators use `permissions: {}`. Write scopes exist only in the publish jobs (section 15.5).
- Every action is pinned to a full commit SHA; every checkout sets `persist-credentials: false`, so the
  token is not left in `.git/config` for later steps. Untrusted values (`ref_name`, comment bodies) reach
  scripts through `env:`, never by interpolation into the script.
- `claude.yml` and `claude-code-review.yml` (Claude app) follow the same rules: top-level `contents: read`, job
  permissions read-only plus `id-token: write` (required by the action to obtain its GitHub App token by OIDC;
  the app token, not `GITHUB_TOKEN`, performs writes) and `persist-credentials: false` (the action configures
  its own git authentication). They use `CLAUDE_CODE_OAUTH_TOKEN`, which is not available to fork pull
  requests. All workflows are covered by `scripts/tests/test_ci_workflows.py`.
- `claude-code-review.yml` loads a plugin in the job that holds that token. Anthropic's marketplaces point at
  plugin sources on a branch, so the workflow writes its own one-entry marketplace naming the
  `claude-plugins-official` commit (`PLUGIN_SHA`) of the `code-review` plugin; a test rejects a marketplace
  given as a URL. Dependabot does not update this pin: review the diff of `plugins/code-review` and change the
  SHA by hand. The action's own pinned SHA remains covered by Dependabot. Both Claude workflows are currently
  switched off manually on GitHub (2026-12-25), so no run has proven this step: check it on the first run
  after they are enabled.

### 15.5 Image publishing (SHOP-080, ADR-0025)

- Registry: GHCR, $0 for public packages. Credential: the job's `GITHUB_TOKEN` with `packages: write`, only
  in `publish-arch` and `publish-manifest`, which run only for a semantic-version tag (`v*`) whose commit is an
  ancestor of `main`, or a manual run on `main` or on such a tag. No push on pull requests or `main` pushes.
- Only a commit proven green is published (`scripts/release_gate.py`, `actions: read` on the `plan` job): the latest
  `ci.yml` and `security.yml` runs on `main` for exactly that commit succeeded, with `CI result`, `Security result` and
  `Gitleaks`. It reads workflow runs by workflow file, so a commit status or a same-named check of another app,
  workflow or pull request run cannot satisfy it. It fails closed and never waits.
- The published image is the scanned one: the scan job exports the image it scanned and reports the archive's
  SHA-256 and the image ID as job outputs; the publish job compares the downloaded archive and the loaded
  image against those outputs (not against a file that travels in the artifact) and pushes it; nothing is
  rebuilt. Trivy gates (section 15.1) run before and block publishing. The SBOM is attached to the release,
  add-only (no `--clobber`), and only if it names the image ID of the published image (`scripts/verify_sbom.sh`).
- Published release images are rescanned weekly (`released-images.yml`, read-only, fails on CRITICAL), because a
  published image is never rebuilt.
- Tags `sha-<commit>-<arch>`, `sha-<commit>` and `<version>` are never overwritten (`scripts/publish_images.sh`,
  tested with a stub registry); a rerun of a complete earlier publish of the same commit keeps it. The
  registry itself does not enforce immutability, so package write access must stay limited to the owner.
- Publishing authority was a workflow file only. Controls added: tagged commit must be on `main`, the three
  publishing jobs use the `release` environment, and CODEOWNERS covers the workflows and gate files.
  Both repository settings now exist (created 2026-12-18, owner-approved): the `release` environment with
  deployment policies limited to branch `main` and tags `v*`, and the `release tags` ruleset on
  `refs/tags/v*` (creation, update, deletion and non-fast-forward updates restricted to the admin bypass).
- CODEOWNERS (`.github/CODEOWNERS`) is **advisory**: this is a single-maintainer repository and the ruleset
  requires no approving review, so it requests reviews but enforces nothing.
- Published architectures: `amd64` only for now (`PUBLISH_PLATFORMS`, SHOP-083). The arm64 frontend image fails
  the HIGH-with-fix gate on busybox CVE-2026-124747 (fix r35 is x86_64 only in Alpine 3.24); the owner chose
  not to add an exception. arm64 jobs are informational and gate nothing; restore criteria are in ADR-0025.
- Not yet: image signing or build provenance attestations.

## 16. Docker and Kubernetes Security

**Status:** Docker and Compose implemented. The Kubernetes controls are part of the Helm charts
(SHOP-086, [ADR-0027](adr/0027-local-kubernetes-topology.md)), checked in CI and proven in a local cluster by
`scripts/cluster.sh proofs` ([results](evaluations/cluster-batch-b-2026-12.md)). Argo CD
(SHOP-087) is checked in CI and proven there too (section 16.1, [GITOPS.md](GITOPS.md)). Nothing runs in a cloud.

| Area | Control | Milestone |
|---|---|---|
| Images | Multi-stage builds, bases pinned by tag and digest, non-root user, no secrets in layers, `.dockerignore`, health checks, no package managers, compilers, tests or dev dependencies in runtime images, bytecode compiled at build time (`uv sync --locked --no-dev`, `npm ci`). Implemented in SHOP-075 (verification: `docs/evaluations/images-2026-12.md`); image scanning in CI is SHOP-079 | Basic M1 (SHOP-122), hardened M7 (SHOP-075, implemented) |
| Compose | Local launch (`scripts/up.sh`, SHOP-076): the env file is generated only when absent, from local randomness (`/dev/urandom`), mode 600, git-ignored, never printed or overwritten, and the script refuses to combine a new env file with an old database volume; the `test` overlay keeps PostgreSQL data in tmpfs; the `perf` stack is a separate project with its own volume and a database name the perf tooling accepts only if it ends in `_perf`. Ports bound to `127.0.0.1`; configuration from `.env`; named volumes; each container receives only the database credentials it needs (frontend none; backend the application role; `migrate` the migration role; PostgreSQL the bootstrap values), checked by `scripts/tests/test_compose_credentials.py`. Implemented for PostgreSQL in SHOP-022 | M1–M5 |
| Database roles | Separate migration role (schema owner, no superuser), application role (data privileges only) and a SELECT-only MCP reader role on the catalog relations (SHOP-082, section 7.7); test and performance databases separate from development data; statement timeout on application connections ([ADR-0011](adr/0011-postgresql-search-and-data-access.md)). Implemented in SHOP-022 and SHOP-023 | M2 |
| Runtime | `read_only: true` with tmpfs for `/tmp` and the Next.js cache, `cap_drop: [ALL]`, `no-new-privileges`, no privileged containers, `init: true` and graceful SIGTERM shutdown for the backend, worker and frontend (in Kubernetes after a drain file in `/tmp`, which only makes a server end its connections and holds nothing; the one command allowed before a stop, checked in CI); PostgreSQL keeps only the capabilities its entrypoint needs (NFR-SEC-018). Implemented in SHOP-075 | M7 |
| Kubernetes workloads | Numeric non-root users (PostgreSQL included), no capabilities, read-only root, seccomp `RuntimeDefault`, requests and limits, no Kubernetes token, `enableServiceLinks: false`; the namespaces enforce the `restricted` Pod Security level (FR-DEV-019) | M8 (SHOP-085 proofs; SHOP-086 charts) |
| Kubernetes network | Default deny in both directions, one rule per allowed connection. **The backend trusts `X-Forwarded-For` from the whole pod range, so the rule that only the frontend reaches port 8000 of the backend is a security control:** without it any pod could choose its own client address and avoid the sign-in limits. Policies don't bind the node itself, so whoever controls the node (or Docker) can still do that. CI compares every policy of the charts literally with a list written by hand from ADR-0027 (`scripts/chart_checks/network.py`), so any other peer, port or address range fails. That shows what the charts ask for. That the cluster enforces it is proven live for 57 connections, among them mail servers (port 25), the cloud metadata address, the Kubernetes API, and a pod that may open any connection itself | M8 (SHOP-085 proofs; SHOP-086 charts) |
| Local cluster | API and storefront port on `127.0.0.1` only; own kubeconfig (mode 600, git-ignored); tools checked by checksum, images pinned by digest; the project's own images are scanned before loading and never published; findings in the official PostgreSQL and Redis images are reported, not gated. PostgreSQL's root helper `gosu`, which holds one critical and 29 high findings, is covered by an empty file in the pod and cannot run. In Compose it does run, once at each start. The other critical finding, `libxml2` CVE-2026-6653, has no fix in Debian yet and is in both. A scan that doesn't finish stops the load | M8 (SHOP-085) |
| Secrets in Kubernetes | Local: one Secret per workload with only what it needs, from random values, never in Git, in Helm values or in the output; the values reach `kubectl` through standard input, not as arguments (SHOP-092). The frontend and Mailpit have none, and only the migration has the migration role. Stored unencrypted in the node, so for throwaway values only (ADR-0027). Cloud: a managed secrets service (SHOP-093, SHOP-100) | M8 (SHOP-092) |
| GitOps | Argo CD deploys only from Git, and manual changes are undone (FR-DEV-013). Checked in CI and proven in the local cluster on 2026-12-27. **Kubernetes rights are the limit, not Argo CD's own settings:** in the namespace `eshop` it can write the seven kinds of the charts, cannot read or change Secrets, cannot delete volumes, Services, ConfigMaps or the database's StatefulSet, and has no rights in the rest of the cluster. Every right and the accepted finding: section 16.1. Its project allows one repository, one namespace and the same kinds; the project `default` is closed. Repository access is read-only without credentials | M8 (SHOP-087) |
| Argo CD itself | Manifest pinned by commit and checksum, images by digest, namespace on the `restricted` level, default deny in both directions; only the repo server reaches the internet, on port 443 and public addresses only; the controller and the web server reach the Kubernetes API at its one address, which the script fills in. All settings, arguments and fixed variables are compared as a whole in CI (`scripts/gitops/rules_settings.py`), so a further key such as `server.disable.auth` fails. Kustomize and Jsonnet are off. The web server runs only during `argocd ui`, reachable through a port-forward on `127.0.0.1`; no anonymous access, no API tokens, sessions of 8 hours, and the admin password goes to the clipboard, never to the screen. Whoever can merge to `main` decides what runs | M8 (SHOP-087) |
| Findings in the Argo CD image | v3.6.7 is the newest release (checked 2026-12-26) and fixes all advisories published for Argo CD. Trivy reports 1 critical finding (all are counted) and 17 high ones for which a fix exists, in the bundled libraries and tools (scan of 2026-12-29, the counting of `scripts/cluster.sh images`). The critical one, CVE-2026-37236 in grpc-gateway, bypasses method rules of a proxy in front of the server; there is no such proxy, and the server is normally off. Reported, not gated, like the other upstream images | M8 (SHOP-087) |

### 16.1 Argo CD: exact rights and the two accepted findings KSV-0056

**Decisions:** approved by the project owner on 2026-12-27, for M8 Batch C (SHOP-087) and the local kind cluster only. On 2026-12-28
the owner extended the second one to exactly three more Services, `backend-metrics`, `worker-metrics` and `watchdog-metrics`,
under the ten conditions below. Neither is valid for AWS, EKS, staging or production.

| Accepted finding (Trivy KSV-0056, HIGH) | File, one exception each | Why it is accepted |
|---|---|---|
| Argo CD may change NetworkPolicies | `deployment/argocd/install/access.yaml` | It deploys the policies of the application. Without this right it could neither bring a new connection nor restore the default deny after a manual change |
| Argo CD may change Services | `deployment/argocd/install/access-services.yaml` | It deploys the Services `backend`, `frontend`, `postgres`, `redis`, `mailpit` and, since 2026-12-28, `backend-metrics`, `worker-metrics` and `watchdog-metrics`. Without this right it could neither create them nor repair a manual change |

The rule reports both because whoever can change these objects can open the network or lead traffic elsewhere.

| Account and namespace | Rights |
|---|---|
| Controller in `eshop`, role `argocd-network-policies` (first finding) | NetworkPolicies: get, list, watch, create, patch, delete. `delete`, because a rule that disappears from Git must stop allowing its connection |
| Controller in `eshop`, role `argocd-services` (second finding) | Services: get, list, watch, create, patch. No delete. No update either, although condition 4 would allow it: Argo CD changes Services with `patch` |
| Controller in `eshop`, role `argocd-deploy` | ConfigMaps, volume claims, StatefulSets: get, list, watch, create, patch. Deployments: also delete. Jobs: also update and delete, because the migration is replaced before every sync. Pods, ReplicaSets: get, list, watch |
| Controller in `argocd` | Its ConfigMaps, Secrets and projects: get, list, watch. Applications: also update and patch. Events: create |
| Web server in `eshop`, role `argocd-view` | Get on the same kinds, list on events |
| Web server in `argocd` | ConfigMaps, projects: get, list, watch. Applications: also update and patch. Secrets: get, list, watch, create, and update or patch only for its password hash and signing key. Events: create, list |

There is no ClusterRole and no ClusterRoleBinding. What remains outside these roles is what Kubernetes gives every account:
reading the list of API kinds and asking about its own rights. The Secrets in `argocd` are those of Argo CD itself, and it
cannot run without them; it has no direct right on any Secret in `eshop`.

**What the API server itself refuses** (`deployment/kubernetes/admission.yaml`, built into Kubernetes as
ValidatingAdmissionPolicy, `failurePolicy: Fail`). It applies in `eshop` to everybody, the administrator included, for new and
changed objects:

| Object | Allowed |
|---|---|
| Services | Only `backend`, `frontend`, `postgres`, `redis`, `mailpit` and, for the metrics, `backend-metrics`, `worker-metrics` and `watchdog-metrics`, each with exactly its port and selector. All are ClusterIP; only `frontend` is a NodePort, on 30080. No LoadBalancer, ExternalName, external address, headless Service or named port, also not through the status |
| Endpoints and EndpointSlices | Written only by the controllers of Kubernetes, so nobody can lead `postgres` to another address by hand |
| NetworkPolicies | Only the 30 of ADR-0027 and ADR-0028, each with exactly its pods, peers and ports. Two of them, from the API and the worker to the Collector, are approved all the time and exist only while traces are on |
| Default deny | Argo CD may not delete it |

Argo CD has no right on these rules, so a merged commit cannot change them. The setup script applies them before it creates the
namespace, and continues only when the API server really refuses a forbidden object with this version of the rules.
Another policy or binding can only refuse more, never allow more. How an approved change is made:
[GITOPS.md](GITOPS.md) section 2.1.

**What else keeps it narrow:**

- `scripts/gitops/rules_access.py` lists every right by hand, and CI compares it exactly. This is needed: Trivy itself doesn't
  notice when somebody adds Ingresses, roles or all verbs to an excepted file (tried on 2026-12-27).
- `scripts/chart_checks/network.py` and `services.py` hold every NetworkPolicy and Service literally, and CI compares them with
  what the Applications really render, including their values files.
- CI renders the charts with the Helm in Argo CD's own image and the options of the Applications, and compares the result with
  the committed pictures (`tests/charts/pictures`). The Applications can use nothing but Helm and the two reviewed value files.
  Every object, label and setting in the pictures is approved by hand in `scripts/chart_checks`.
- Nothing may hide a change there: no Git attribute that suppresses a diff, no unusual characters, no very long lines, and no
  links except the six to shared files.
- `tests/admission` starts a real API server of the pinned version in CI, without a node, and sends it about 340 forbidden
  objects, as new ones and as changes. It also asks with exactly the real rights of Argo CD on Services.
- The project allows one repository, one namespace and the seven kinds of the charts. Argo CD does not see Secrets, roles and
  cluster-wide objects in Git: they are not applied, the sync goes on without them, and the Application shows a warning.
- `scripts/cluster.sh argocd verify` reports missing or changed rules of the API server, existing Services, policies and addresses that
  break them, and manual changes to Argo CD itself: the content of its settings, rights, Services, network rules and workloads
  with the owners of their pods, its projects, and the entry for this cluster. The shop's workloads, Services, network policies and
  ConfigMaps are compared in the same way, because Argo CD doesn't notice an addition inside an existing object, for example a second container
  that uses a Secret ([GITOPS.md](GITOPS.md) section 3). `verify` reports it only when somebody runs it. Of Secrets, service
  accounts, Ingresses and some other kinds it reads the names only. It does not see labels, annotations, finalizers and owners of an
  object itself, here and in Argo CD's namespace, or kinds that the table in GITOPS.md does not list. It does not compare
  `Job/migrate`: that Job may rightly differ from Git, after a reverted failure or a commit that changes only the migration. So a Job
  that somebody created by hand under this name is not noticed.
- What `verify` and `sync` read from the cluster decides nothing on the administrator's computer: the commit comes from this
  computer and must be a whole hash, the repository and the value files come from the checkout, and a chart with a link or path out of
  its folder is refused before Helm reads it.
- `verify` also reports what somebody added: another binding for an account of Argo CD anywhere in the cluster, another Secret,
  Application or pod in its namespace, a debug container in a pod, and another object in `eshop` ([GITOPS.md](GITOPS.md) section 3 lists
  the kinds). There it also knows the Role and RoleBinding of the monitoring: they may be missing, but not differ from Git. It does
  not compare the content of Argo CD's own Secrets, which it never reads, its definitions (CRDs), or a single running pod with its workload.
- `scripts/cluster.sh argocd install` sets all of that back, except what somebody added: those objects stay, and `verify` names them.
  It also cannot change two fields that Kubernetes fixes for the life of an object: the role that a RoleBinding names (`roleRef`) and the
  selector of a workload. If somebody deleted such an object and created it differently, `install` stops with an error and `verify`
  still reports it: delete that object by hand, then run `install` again (from the code, not tried in a cluster).
- `scripts/cluster.sh argocd proofs` tries forbidden changes and connections in the cluster. On 2026-12-27
  all 317 checks passed, with no forbidden connection open before, during or after a sync, a repair or a rollback.

**The three metrics Services: the ten conditions of 2026-12-28.** "Live" is `scripts/cluster.sh monitoring proofs --services`
(`scripts/monitoring/metrics_access.py` and `metrics_values.py`). **On 2026-12-29 all 204 checks passed** (92 about rights, 39 about connections, 73
about numbers), with the shop deployed from commit `11253fb` and 37 demo orders placed before, and again in the certification on `478bf07` and `a11437f`. A first run on 2026-12-28 passed 174 of 174, but its search for IDs was too weak.

| Condition | How it is enforced | What proves it |
|---|---|---|
| 1. Local kind cluster and shop namespace only | The Role is in `eshop` only; the exception is not valid elsewhere | `tests/argocd/test_access.py`; live: creating them in four other namespaces is refused |
| 2. ClusterIP only, nothing public | The API server refuses every other type, `externalIPs` and load balancer addresses | `tests/charts/test_metrics_services.py`, `tests/admission`; live: refused, and no connection from this computer or one beside the cluster |
| 3. Selectors and ports of their own pods | The API server knows one port and one selector for each name | `tests/admission`: another port, port of the pod, second port, other or wider selector, other name, new and as a change; live: the same |
| 4. Least rights, no delete, no wildcard | get, list, watch, create, patch. The condition would also allow `update`; Argo CD does not need it, so it stays refused | `tests/argocd/test_access.py` (exact list), `tests/admission` with the real Role; live: every verb, `update` and `delete` refused |
| 5. Only authorized monitoring workloads connect | NetworkPolicies: 9464 accepts Prometheus and, by design, the project's own Watchdog, which asks the API there whether it is ready; 9465 and 9466 Prometheus only | `tests/charts/test_metrics_services.py`; live: 26 forbidden connections, by name and by address. From `monitoring` and a third namespace only the rules of the receivers can refuse; the pods in `eshop` are already stopped by their own rules. That the receivers also refuse a pod of their own namespace is tried by `scripts/cluster.sh proofs` in the throwaway copy, with the same policies and a pod that may leave (`talker`): 2026-12-28, refused on 9464, 9465 and 9466 (181 of 181 checks in that run) |
| 6. No passwords, tokens, customer data, conversations or sensitive URLs | Labels have fixed values, everything else becomes `other` | `backend/tests/integration/test_metrics_privacy.py`: the real answers of all three after traffic full of markers; live: no marker, no address and none of the cluster's Secrets. Live, 2026-12-29: **met**, with the corrected search; no address and no ID either, and every planted example was found. What the search finds and what not: below the table |
| 7. Bounded labels | Closed sets (`catalog.py`); a wrong method counts as `unmatched`; `sample_limit` for each target | `test_telemetry_metrics.py` (every metric), `test_request_telemetry.py` (unknown paths, methods, codes); live: no new series |
| 8. Expiry stays 2027-03-12 | `security/exceptions.toml` | `tests/argocd/test_access.py` compares the day of both entries; `scripts/security_gate.py check` only refuses one that has passed or is too far away |
| 9. Restrictions verified in the running cluster | | Live, 2026-12-28: **met**, and again on 2026-12-29. Forbidden rights and Services refused (92 checks), forbidden connections refused (39 checks). Open connections as a control show that Prometheus, the Watchdog, both test pods outside `eshop` and a computer beside the cluster can connect at all |
| 10. Prometheus reads all three, metrics are filled | | Live, 2026-12-28: **met**, and again on 2026-12-29. `up` is 1 for all three, the named metrics are above 0, five numbers and the finished jobs agree with PostgreSQL. Orders on 2026-12-29: 37 in Prometheus and 37 in PostgreSQL. This compares paid and failed orders together; Prometheus counted 23 paid and 14 failed, as many as the demo customers were told |

**What the search of condition 6 finds, and what not** (`scripts/monitoring/metrics_private.py`). It looks at the label values. Checked
with 20,000 random values of each kind (`scripts/tests/test_metrics_private.py`), it finds all UUIDs in any form, order numbers, tracking numbers, payment
references, recovery codes, worker names, hexadecimal text from 12 characters, numbers from 5 digits, and 24 small letters. Of base64
tokens it can miss a few: about 2 in 1,000 with 8 bytes, hardly any with 16. Of 8-byte base32 tokens in small letters it misses about 7%, those without a digit. **It is a second look, not the protection, and it does not find every
ID:** an ID that looks like a word, a number of up to 4 digits, random text shorter than 10 characters, or a person's name is not
noticed. The protection is the contract: a label accepts only its listed values, and everything else becomes `other`. The live
proof plants one invented example of each kind in a copy of the real answer, and each has to be found. It keeps the three answers in
`.cluster/eshop/metrics-answers` (mode 600, not in Git, never with a Secret in them), so that a better search can be repeated on them.
"Never with a Secret" covers the values of 12 characters or more in the cluster's Secrets; shorter ones are not searched for.

**What the live proof changes, a few minutes (estimate).** Nothing in the rules: no network policy in `eshop` and no rule of the API
server is added or changed. It starts one pod each in `eshop`, `monitoring` and a namespace of its own; the one in `monitoring`,
`proof-talker`, may open any connection. All of it is removed at the end, also after Ctrl+C, SIGTERM and a closed terminal, the open rule
first. After a kill (SIGKILL) or a crash of the computer it stays: `scripts/cluster.sh monitoring status` then fails and names it, and
`scripts/cluster.sh monitoring down` or the next run removes it.

**What cannot be enforced, and the remaining risk:**

- **The administrator of the cluster can remove the rules.** Whoever has the kubeconfig of the local cluster can do everything.
  `verify` notices it afterwards; nothing prevents it.
- **The binding of the storefront port to 127.0.0.1 is a setting of kind and Docker.** Kubernetes neither sees nor enforces it.
  CI checks the definition, `cluster.sh up` refuses a cluster made from another one, and the live proofs check the real binding.
- **The API server checks neither labels, images nor Secrets of a pod.** A pod that calls itself `backend` gets the connections of
  the backend; one that calls itself `postgres` or `redis` also receives part of their traffic, passwords included. For the metrics this means: a pod in `monitoring` labelled `prometheus`, or one in `eshop` labelled `watchdog`, may read them.
  Creating such a pod needs rights in that namespace. Any pod in
  `eshop` can mount any Secret of that namespace. Whoever takes over the controller could do this. Against a merged commit
  stand the chart checks and the review.
- **The owner's GitHub account alone decides what runs.** Argo CD does not check signatures of commits, and the ruleset of `main`
  requires checks but no approval by a second person (single maintainer). Whoever takes over that account can merge.
- **The web page can change what an Application follows.** Whoever is signed in as `admin`, or has taken over the controller, can point an
  Application at another commit or branch of the same repository or override its values, without a merge. The rules of the API
  server, the project and the rights still hold. `verify` reports it; `argocd install` sets it back.
- **Argo CD can delete a single NetworkPolicy that is not a default deny.** That closes a connection and opens none.
- **Whoever can merge to `main` and gets the administrator to apply weaker rules** can open the network. Two steps are needed, and
  the review stands against both.
- **Objects from before the rules** are refused only when they change. `verify` finds them.

**End:** both exceptions expire on 2027-03-12. Remove one when Argo CD no longer manages that kind, and both before this
installation is used for anything but the local cluster. A renewal needs a new review and the owner's approval. The
independent security and QA reviews of the final state came before the merge (pull request #198). Both exceptions belong in the M8 acceptance report.

### 16.2 Monitoring (SHOP-089)

Checked in CI and run in the cluster, last on 2026-12-29; what was not shown there: [MONITORING.md](MONITORING.md) section 6. `scripts/monitoring/rules.py` and
`network.py` hold every right and connection by hand, and CI compares them exactly.

- **Rights in Kubernetes:** one account, kube-state-metrics, may list and watch pods, Deployments and StatefulSets in the namespaces
  `eshop` and `monitoring`. No ClusterRole, no Secrets, no ConfigMaps, nothing that changes anything. A pod's description contains its
  settings but no secret value, because the charts take Secrets by name. No other pod gets a token. Trivy has no finding
  and no exception here.
- **Pods:** namespace on the `restricted` level, own numeric users, read-only root, no capabilities, limits. Images pinned by digest
  and never pulled by the cluster.
- **Network:** default deny in both directions. Nothing reaches the internet. kube-state-metrics reaches one address outside the pods,
  the Kubernetes API on 6443; `monitoring up` fills it in and stops when it is not clear. New ways into `eshop`: Prometheus to three metrics
  ports, Alertmanager to Mailpit, and into `argocd`: Prometheus to the metrics port of the controller. Inside `eshop`: the Watchdog
  to PostgreSQL, Redis and the backend's metrics port. **Port 8000 of the backend, which believes the forwarded client address,
  still accepts the frontend only** (ADR-0028).
- **Pages:** Services inside the cluster only, opened by a port-forward on `127.0.0.1`. Prometheus and Alertmanager have no sign-in,
  so whoever controls the cluster can read them and silence alerts, and while `monitoring ui` runs, every program on this
  computer. Prometheus allows no other web page to read its answers. Grafana needs a password: random, in a Secret, copied to the
  clipboard, never printed. Anonymous access, sign-up, sharing, the installation of plugins, usage reports and update checks are off. Of the data sources in its image only the one for Prometheus starts.
- **Content:** no label names a person (section 14); numbers about orders and queues are internal. Mails contain metric labels only
  and stay in Mailpit.
- **Traces:** the Collector drops every attribute that is not on the list, all events and links, status texts and the trace state
  (`tests/monitoring/test_traces.py` sends markers through the real one). Names of spans, scopes and services pass: a trace is useless
  without them, and the application builds them from fixed words and route templates. Jaeger keeps traces in memory only.
- **Watchdog:** its own database role and Redis account, with passwords of their own that no other pod but the servers has.
- **Findings in the images** (Trivy, 2026-12-27, ARM64; critical / high with a fix; reported, not gated, no exception): Prometheus
  0 / 6, Alertmanager 0 / 7, Grafana 0 / 21, kube-state-metrics 0 / 0, Collector 0 / 0, Jaeger 0 / 25 (off by default). All are the
  newest releases. They are in Go's standard library, `golang.org/x/net` and Alpine packages. Grafana is 13.4.1 instead of the 13.4.0
  of ADR-0028, because it closes seven vulnerabilities.

## 17. AWS IAM and Least Privilege

**Status: Deferred.** No AWS account access or resource exists. All AWS
work requires explicit approval and a cost proposal (`CLAUDE.md` section
12; `.claude/rules/aws-infrastructure.md`).

Principles for SHOP-094 and later:

- Root account used only for account setup; MFA on every human identity.
- Human access through short-lived, role-based sign-in; no IAM user
  access keys.
- CI uses GitHub OIDC roles restricted to this repository and specific
  branches or environments; separate roles for plan and apply.
- Workload roles grant only the actions and resources needed (for example
  read of named secrets, write to one log group, read/write to one bucket
  prefix); no wildcard actions on wildcard resources.
- Data stores are not publicly accessible; security groups allow only
  required ports from known sources.
- AWS Budgets alerts are configured before the first deployment and are
  **not** spending caps (NFR-COST-005).

## 18. Incident Response

**Status:** the procedure is defined; not rehearsed as an incident. Local monitoring, alerts and runbooks exist since M8 ([MONITORING](MONITORING.md));
everything for a public deployment is **planned**.

| Severity | Examples | Target response |
|---|---|---|
| SEV-1 | Secret exposed publicly; unauthorized cloud spend; data exposed from a public deployment | Immediately when discovered |
| SEV-2 | Authorization bypass found; vulnerable dependency exploitable in a deployed environment | Within 1 day |
| SEV-3 | Vulnerability with no deployed exposure; failed security scan | Within 1 week |

Response steps:

1. **Detect and record:** open a Jira incident (draft may come from the
   DevOps assistant, ADV) with time, reporter and evidence. Do not post
   secrets or exploit details in public issues.
2. **Contain:** revoke or rotate exposed credentials first; disable the
   affected feature flag or endpoint; scale down or tear down cloud
   environments if needed (requires owner approval).
3. **Eradicate:** fix the cause on a `fix/` branch with a regression test.
4. **Recover:** redeploy the fixed image by digest; restore data from
   backup if required (section 19); verify.
5. **Review:** write a short post-incident review (timeline, cause,
   impact, actions) within one week and update this document or the rules.

**Committed secret runbook:** treat the secret as compromised even if the
commit was never pushed or was removed. Revoke and rotate it at the
source, then remove it from the working tree. Rewriting published Git
history requires a force push, which needs explicit owner approval
(`CLAUDE.md` section 12) and does not make the secret safe again.

## 19. Backup and Recovery

**Status: Planned** ([ARCHITECTURE section 12.4](ARCHITECTURE.md#124-backup-and-recovery)).

- Local and CI data is reproducible from seeders; no backup is required.
- Cloud environments meet RPO ≤ 24 hours and RTO ≤ 4 hours
  (NFR-REL-006) using managed snapshots or scheduled `pg_dump` to
  encrypted storage, decided with the AWS platform.
- Backups are encrypted, access-restricted and retained only as long as
  needed; restore is tested before any public deployment and after major
  schema changes.
- Destructive database operations (drop, truncate, restore over existing
  data) require explicit owner approval.

## 20. Security Testing Requirements

| Test | Scope | Milestone |
|---|---|---|
| Unit tests for password policy, hashing parameters, CSRF validation, CSV escaping | Backend | M3, M5 |
| Authorization sweep: every endpoint × every role, including object-level cases | API tests | M3, M4 |
| CSRF tests: missing, invalid and cross-origin requests rejected | API tests | M3 |
| Rate-limit tests including back-off and `Retry-After` | API tests | M3 |
| Injection tests: SQL metacharacters, HTML and script payloads in all text inputs and imports | API tests | M3, M5 |
| Upload tests: oversized, wrong type, malformed and formula-injection files | API tests | M5 |
| SSRF tests: private addresses, redirects and DNS rebinding cases | Integration tests | M5 |
| Prompt-injection and tool-authorization suite | AI evaluation | M6 |
| Secret, dependency and image scans | CI | M1, M7 |
| Security review against OWASP Top 10 and OWASP Top 10 for LLM Applications, plus a log leakage scan | Whole system | SHOP-082: recorded in section 20.1 (2026-12-25); repeated before any public deployment (NFR-SEC-020) |

**Shared-environment start-up requirements** (`APP_ENV` staging or production; the application
refuses to start otherwise, naming the variable and never its value): `APP_DEBUG=false`,
`SESSION_COOKIE_SECURE=true`, HTTPS allowed origins, `POSTGRES_PASSWORD` and `REDIS_PASSWORD`,
`ADMIN_MFA_REQUIRED=true` with a valid `MFA_ENCRYPTION_KEY`, and `LOG_PSEUDONYM_KEY`. Local,
development and test keep staff MFA optional.

### 20.1 OWASP review (SHOP-082, NFR-SEC-020)

The full review, with controls, tests, open and accepted items per category, is in
[OWASP review 2026-12](evaluations/owasp-review-2026-12.md). It covers commit `b5b21c4` (2026-12-25) against the
OWASP Top 10:2025 and the OWASP Top 10 for LLM Applications 2025 (a 2026 edition of the LLM list exists and is
not covered).

| List | Met | Partly met | Not applicable |
|---|---|---|---|
| Web (A01 to A10) | A05 | A01, A02, A03, A04, A06, A07, A08, A09, A10 | none |
| LLM (LLM01 to LLM10) | LLM05 | LLM01, LLM02, LLM03, LLM04, LLM06, LLM07, LLM09, LLM10 | LLM08 |

"Partly met" means that at least one item is open, whatever its severity. It is an AI-assisted internal review of
a local system with a mock LLM provider, not a penetration test by an outside party. It must be repeated before
any public deployment (M10, SHOP-101). `scripts/validate_docs.py` checks that the review has every category with
a result, open items and accepted items.

**Findings of the first review, all fixed:**

| Finding | Resolution |
|---|---|
| M-1 (Medium, A02): the page CSP allowed inline scripts | Per-request nonce CSP (section 8.1, PR #133) |
| M-2 (Medium, A02 and A07): staff MFA optional, not forced in shared environments | Start-up validation requires `ADMIN_MFA_REQUIRED=true` and a valid `MFA_ENCRYPTION_KEY` in staging and production (`backend/app/core/settings.py`) |
| L-3 (Low, A04 and A09): `account_ref` was an unsalted truncated SHA-256 of the email | HMAC-SHA256 under `LOG_PSEUDONYM_KEY`, same 12-character length (`backend/app/core/security_events.py`); the key is held to the same 256-bit strength standard as `AI_KEY_SALT` (`backend/app/core/secret_strength.py`) |
| L-2 (Low, A03): `claude.yml` and `claude-code-review.yml` used floating action tags | Pinned to full commit SHAs with version comments; the workflow test now covers every workflow |

Security tests follow `.claude/rules/testing.md`; they are never weakened
or skipped to make a build pass.

## 21. Vulnerability Reporting

eShop_AI is an educational, non-commercial portfolio project with
synthetic data and simulated payments. Reports are still welcome.

- Report privately using GitHub's **private vulnerability reporting**
  ("Report a vulnerability" on the repository's Security tab), enabled
  in SHOP-008. If it is unavailable, contact the
  repository owner through their GitHub profile.
- Do **not** open public issues for vulnerabilities, and do not test
  against any deployment you do not own.
- Include the affected component, steps to reproduce and impact.
- Expected handling: acknowledgement within 7 days and a fix or mitigation
  plan following the severity targets in section 18. There is no bug
  bounty.

## 22. Maintenance

Review this document at every milestone exit and whenever a control's
status changes from Planned to Implemented. Record significant security
design changes as ADRs.
