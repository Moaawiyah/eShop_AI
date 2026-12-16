# ADR-0019: Local Mail Catcher (Mailpit)

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (accepted at the M5 acceptance, 2026-12-16) |
| Jira | SHOP-057 |

## Context

Notification management (FR-PLAT-012) and password reset (FR-AUTH-009) deliver
email, but real email delivery is out of scope. UD-15 left the local catcher
open. The catcher must be free, maintained and permissively licensed, run as a
container in the local Compose stack (ADR-0006, FR-DEV-001), accept SMTP
without credentials, expose an HTTP API so end-to-end tests can read messages,
and never relay to the internet.

Facts about the candidates come from general knowledge plus a check of the
Mailpit repository on 2026-12-16 (release v1.35.1 published 2026-12-13,
MIT licence, not archived). MailHog's status is from general knowledge: no
release since 2020.

## Decision

Use **Mailpit** (`axllent/mailpit`, MIT) as the local mail catcher, pinned to an
exact image tag in `compose.yaml`. It is a development tool only.

- SMTP on 1025 and the web UI/API on 8025, published on `127.0.0.1` only. No
  SMTP authentication or TLS is configured, so it cannot be a real relay, and
  Mailpit stores messages locally without forwarding them.
- The backend talks to it through an `EmailSender` port
  (`app.platform.notifications`) with an SMTP adapter in
  `app.integrations.mail` (stdlib `smtplib`, run in a worker thread; no new
  dependency). The adapter has no credential setting, and the configured host
  must be loopback, a single-label Compose service name or a private address;
  a public host name or address fails settings validation.
- Email is disabled unless `MAIL_CATCHER_HOST` is set. Tests use an in-memory
  adapter and one loopback stub server for the SMTP adapter contract test.
- A real email provider (SES, SMTP relay, ...) is a separate decision that
  needs the owner's approval, an ADR and a new adapter behind the same port.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| MailHog | Effectively unmaintained since 2020; an older, thinner API. |
| File sink adapter (write `.eml` files) | No SMTP path is exercised and no UI or API for e2e tests; still a valid test double, covered by the in-memory adapter. |
| smtp4dev (.NET) | Also viable and permissive; heavier image, a smaller user base than Mailpit. |
| Python `aiosmtpd` sink inside the stack | A new dependency and a custom service to maintain for no gain. |
| Real SMTP relay or provider | Out of scope (PRD), needs approval and secrets. |

## Consequences

**Positive**

- One small pinned container serves developers (web UI) and Playwright (HTTP API).
- No new Python dependency; the port keeps a real provider a later, isolated change.

**Negative**

- One more container in the default stack (about tens of MB of memory).
- The pinned tag needs occasional updates (Dependabot watches Docker images).

## Related Requirements and Tasks

- Requirements: FR-PLAT-012, FR-AUTH-009, FR-DEV-001, UD-15
- Tasks: SHOP-057
- Documents: `docs/ARCHITECTURE.md` (notification manager), `docs/DEVELOPMENT.md`, `docs/SECURITY.md`

## Reconsideration Conditions

- Mailpit is archived or has no release for 12 months.
- A real delivery channel is approved (new ADR, new adapter).
