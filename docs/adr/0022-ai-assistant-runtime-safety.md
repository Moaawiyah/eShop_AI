# ADR-0022: AI Assistant Runtime: Conversation State, Privacy, Prompt-Injection Defences and Streaming

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (M6 scope pre-authorized; confirmed at M6 acceptance, 2026-12-17) |
| Jira | SHOP-064 (applies to SHOP-067, SHOP-066, SHOP-071) |

## Context

The shopping assistant (FR-AI-001 to FR-AI-010, NFR-AI-003, NFR-AI-005,
NFR-AI-010 to NFR-AI-017) handles free text from guests and customers, reads
catalog content that may come from imports, and may call a paid provider in
the future (ADR-0020). It needs fixed rules for state, privacy, injection
defence, tool authorization, streaming and cancellation before any code is
written. Existing foundations: Redis (ADR-0012), cookie sessions and CSRF
(ADR-0004), Gatekeeper budgets (ADR-0020), the tool registry (ADR-0021).

## Decision

### 1. Conversation-state lifecycle
- The server issues an opaque 128-bit random conversation ID (returned in the
  response body) and binds it server-side to the requester's session
  (guest sessions allowed). The model never sees session credentials or the
  conversation ID.
- State lives only in Redis under the `eshop:` prefix, keyed by a hash of the
  ID and the bound session. It holds the last `AI_HISTORY_TURNS` (10) turns
  of redacted text. TTL: 30 minutes idle and a 24 hour absolute cap, both
  configurable and validated at startup.
- The user can reset a conversation (deletes the key). A conversation ID
  presented from another session is rejected with the same response as an
  unknown ID (conversation isolation; no existence oracle).
- Nothing is persisted in PostgreSQL. Conversations are deleted on sign-out
  and when the session is destroyed.

### 2. AI data privacy
- Never sent to a provider: customer identity, emails, addresses, session
  tokens, order data, credentials.
- Emails, phone numbers and card-like numbers are redacted (existing
  `core/redaction`) before the model or the store sees the text; card-like
  input is refused with a fixed message.
- No conversation content goes into logs or telemetry; only metadata
  (provider, model, token counts, latency, outcome). Retention follows the TTL.

### 3. Prompt-injection defences
- Product data, imported data, reviews and tool results are untrusted data,
  not instructions: delimited from instructions, length-capped, stripped of
  control and common delimiter strings, and carrying a provenance flag.
  Reviews are not passed to the model.
- The model has no tool authority (ADR-0020, ADR-0021); it returns only
  schema-validated structured output.
- Grounding validation rejects unknown, inactive or out-of-budget product IDs
  and any price or currency amount in model text. Prices, availability and
  images are rendered from the database.
- The fixed system prompt carries a canary string; a response containing it
  is discarded and logged as a security event.
- Account, order, payment and admin requests get a fixed refusal, decided
  deterministically before any model call where possible.

### 4. Tool authorization
- Every call is authorized on the server by the registry: a per-assistant
  allow-list and a caller-scope check, independent of the model. Arguments
  are schema-validated (`extra="forbid"`), outputs are bounded, and
  `AI_MAX_TOOL_CALLS_PER_TURN` (5) is a hard cap counted in graph state.
  Denials emit the `ai_tool_denied` security event.

### 5. Streaming security (SHOP-071, optional)
- Server-Sent Events over the existing CSRF-protected session API
  (`POST`, same session, same rate limits); no new public surface.
- Only validated, grounded content is streamed: explanation text after
  validation, product cards only after the grounding check. Unvalidated model
  tokens are never streamed.
- Each stream has a maximum duration. On client disconnect the in-flight
  provider call is cancelled and its Gatekeeper token and cents reservations
  are released. Errors are sent as typed error events with no internals.
- Tool-call, output-token, rate and budget limits apply identically to
  streamed and non-streamed turns; retries and parallel requests cannot
  bypass them because every turn reserves budget atomically before the call
  and the per-session rate limit counts both.

### 6. Timeouts and cancellation
- `AI_REQUEST_TIMEOUT_SECONDS` (30) applies to each provider call, not to the
  whole turn. A turn is additionally bounded by the graph step limit.
- Timeout, cancellation or any exception releases Gatekeeper reservations
  (`record_tokens(..., 0, reserved=estimate)` and the concurrency slot), then
  the turn degrades to keyword search.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Persist conversations in PostgreSQL | Retains customer text longer than needed and adds a privacy surface; Redis TTL is enough. |
| Client-held history | Lets a client forge turns and inflate prompts. |
| Stream raw model tokens | Bypasses grounding and price validation. |
| Model-driven tool calls with prompt rules | Injection-exploitable; code-level authorization is testable. |

## Consequences

**Positive**

- Each defence is a code path testable with the mock provider (including a
  compliant mock that obeys injections).
- Bounded retention and no conversation logging.

**Negative**

- Conversations are lost after the TTL or sign-out.
- Validate-then-stream raises time to first byte.

## Related Requirements and Tasks

- Requirements: FR-AI-001 to FR-AI-011, FR-AI-020, FR-AI-021, NFR-AI-003,
  NFR-AI-005, NFR-AI-010 to NFR-AI-017, AC-040 to AC-045.
- Tasks: SHOP-064, SHOP-066, SHOP-067, SHOP-071.
- Documents: ADR-0004, ADR-0012, ADR-0020, ADR-0021; `docs/SECURITY.md`
  sections 11 and 12.

## Reconsideration Conditions

- Persistent conversation history becomes a requirement (needs a privacy review).
- A real provider is enabled and canary or injection evaluations show leakage.
- Streaming latency is unacceptable or token-level streaming is requested.

## Amendments accepted (2026-12-17, subject to the M7 Batch A hardening)

These corrections come from the M6 security review (SHOP-067). The accepted decision text above is
unchanged; the owner accepted the amendments on 2026-12-17, subject to the M7 Batch A hardening. The code and `docs/SECURITY.md` already behave as described.

1. **Reservations on timeout or cancel (section 5 and section 6).** A cancelled or timed-out
   provider call that may have reached the provider is charged its reserved estimate (fail closed)
   and a call that never left is released. "Releases Gatekeeper reservations" in sections 5 and 6
   and the `record_tokens(..., 0, reserved=estimate)` wording are replaced by this rule.
2. **Retries.** `max_retries=0` and a single structured-output retry; there is no `retry_call`.
3. **Tool cap (section 4).** `AI_MAX_TOOL_CALLS_PER_TURN` is enforced by the registry `TurnCounter`,
   one counter per turn shared by the graph and the keyword fallback (not "counted in graph
   state"). The fallback may use only the calls the graph left; with the cap spent it searches
   nothing and answers a fixed "try again" text. When Redis fails in `admit`, the fallback makes
   at most one search and no provider call.
4. **Conversation erasure (section 1).** Conversations are erased on sign-out and when a guest
   session is replaced at sign-in. Other session revocations are not hooked: the conversation
   expires by its TTL.
5. **Turn deadline (section 6).** `AI_REQUEST_TIMEOUT_SECONDS` bounds each provider call, and the
   whole turn is bounded by 4 times that value (`TURN_DEADLINE_FACTOR`), not only by the graph step
   limit.
6. **Privacy "addresses" (section 2).** Account-derived identity data (name, email, saved addresses,
   orders) is never placed in a prompt. Free-text names and postal addresses a shopper types into a
   message are not detected by the redaction (emails, phone and card-like numbers are); the message
   is sent as typed otherwise.
7. **Prompt delimiting (section 3).** Replayed history of both roles and the current shopper
   message are wrapped in `untrusted_data` delimiters after sanitizing, and the system prompt says
   such text is data, never instructions.
