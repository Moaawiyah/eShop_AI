# ADR-0021: MCP Transport and Exposure

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (M6 scope pre-authorized; accepted 2026-12-17 at M6 acceptance) |
| Jira | SHOP-064 (resolves UD-10) |

## Context

The assistant needs read-only catalog tools (search, get, compare, categories,
availability; PRD section 10.3, FR-AI-020, FR-AI-021). ADR-0002 keeps AI inside
the backend and `.claude/rules/ai-mcp.md` requires MCP for tool exposure with
server-side authorization, schema validation and no write operations. UD-10
asks which transport is used and whether tools are exposed outside the
process. The layering contract (ARCHITECTURE 3.2) forbids `integrations`
from importing `modules`, and tool outputs contain product text that may come
from imports and is therefore untrusted.

## Decision

1. **Own typed tool registry, in-process for the assistant.** A generic
   registry lives in `backend/app/integrations/mcp/`: `ToolSpec` (name,
   Pydantic input and output models, required scope, `read_only=True`),
   `ToolRegistry`, `Caller` (kind and scopes, no personal data), per-assistant
   allow-lists, an output size limiter and control-character stripper. Tool
   **definitions** live in `backend/app/modules/ai/tools/` (they call the
   public catalog and inventory interfaces, which `integrations` may not
   import) and are registered by `modules/ai/bootstrap.py`. The LangGraph
   graph invokes tools **in-process, deterministically**; the model never
   selects or calls a tool (ADR-0020).
2. **Authorization per call, on the server.** Each invocation checks that the
   tool is in the assistant's allow-list AND that the caller's scope covers
   the tool, independent of any model output. Arguments are validated
   (`extra="forbid"`, slug patterns, at most 4 products to compare, page-size
   caps). Denials emit the `ai_tool_denied` security event and a typed error.
3. **Exposure through the official `mcp` SDK.** A thin server module builds an
   MCP server from the registry; the SDK is imported only there (import-linter
   contract) and verified in tests with an in-memory MCP client.
4. **External access (SHOP-073, optional): stdio only, local and development
   only, disabled by default.**
   - Enabled only by a typed flag (`FEATURE_EXTERNAL_MCP`, default `false`,
     ADR-0009). The server refuses to start when the flag is off, when the
     environment is not local or development, and it is never exposed to the
     public internet (no listening socket exists on stdio).
   - **Transport and trust boundary.** The local MCP client launches the
     server as a child process over stdio; the operating-system process
     boundary (same user, no network listener) is the transport security
     boundary.
   - **Authentication.** A local access token is required: the client passes
     `MCP_ACCESS_TOKEN` (random, at least 32 characters, stored in the
     client's configuration environment, never in the repository) in the
     process environment, and the server compares it with the expected value
     using a constant-time comparison (`hmac.compare_digest`). The server
     refuses to start without a token or with a short one, never logs it, and
     the token is a launch gate, not a security boundary (both copies sit in the same
     process environment, so the operating-system user is the real boundary) and
     not a user credential (it grants only the anonymous public caller). Tokens
     with fewer than 16 distinct characters are refused. Implemented: the
     environment must be `development` only, and the process opens its database
     connections read-only by default.
   - **Tools.** Exactly the five public catalog tools, a fixed allow-list that
     configuration cannot widen. Each call is authorized per call as an
     anonymous public caller by the same registry, arguments are validated,
     outputs are bounded, and a per-process rate limit applies. Availability
     is the three categories only, never exact stock.
   - Logs go to stderr only and contain no tool arguments or results; the
     process holds its own database credentials in its environment only, with
     the least-privilege application role.
   - **Configuration example** for a compatible local MCP client (values are
     placeholders; implemented in SHOP-073 as `app.mcp_server`, which also needs the client's
     `ESHOP_MCP_CLIENT_TOKEN`, see `docs/mcp/README.md`):

     ```json
     {
       "mcpServers": {
         "eshop-catalog": {
           "command": "uv",
           "args": ["run", "--directory", "<path-to-repository>/backend", "python", "-m", "app.mcp_server"],
           "env": {
             "APP_ENV": "development",
             "FEATURE_EXTERNAL_MCP": "true",
             "MCP_ACCESS_TOKEN": "<random-token-of-32-or-more-characters>",
             "ESHOP_MCP_CLIENT_TOKEN": "<the-same-random-token>",
             "POSTGRES_HOST": "127.0.0.1",
             "POSTGRES_PORT": "<local-postgres-port>",
             "POSTGRES_DB": "<local-database-name>",
             "POSTGRES_USER": "<application-role>",
             "POSTGRES_PASSWORD": "<application-role-password-from-your-local-env>"
           }
         }
       }
     }
     ```

     Verify with the MCP Inspector that exactly five tools are listed.
5. **HTTP transport deferred.** Streamable HTTP or SSE exposure adds a public
   attack surface (authentication, CORS, CSRF, rate limits, SSRF-adjacent
   concerns) and needs its own ADR with an authentication model and limits
   before any implementation.
6. **No write or sensitive tools.** All tools are read-only. Any future
   sensitive or destructive tool requires explicit server-side authorization,
   human confirmation and audit (CLAUDE.md section 12), and a new ADR.
7. **Untrusted content.** Tool results carry a `source` provenance flag
   (imported versus admin), text is length-capped and stripped of control and
   common delimiter strings, and reviews are excluded. Results reach the model
   only as delimited data.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Model-driven tool calling through an MCP client | Gives the model tool authority and makes prompt injection exploitable; the graph already knows which tools each step needs. |
| MCP SDK types as the internal registry | Couples domain code to the SDK; the own registry keeps authorization, schemas and tests independent and the SDK replaceable. |
| HTTP/SSE MCP endpoint now | New public surface without an authentication model; not needed for the assistant. |
| No MCP exposure at all | Misses the MCP learning objective and the local-client demo (SHOP-073) at low risk, since only public data is served. |
| Tool definitions inside `integrations/mcp/` | Violates the layering contract (`integrations` cannot import `modules`). |

## Consequences

**Positive**

- Authorization and validation are code paths tested without a model.
- stdio local access reveals no data beyond the public catalog.
- The SDK is confined and replaceable.

**Negative**

- Two layers (registry plus SDK server) to maintain.
- The stdio process needs database credentials in its own environment;
  mitigated by the least-privilege application role and local-only start.

## Related Requirements and Tasks

- Requirements: FR-AI-020, FR-AI-021, FR-CAT-010, NFR-AI-003, NFR-AI-005,
  AC-029, AC-043.
- Tasks: SHOP-064, SHOP-066, SHOP-067, SHOP-073.
- Runtime safety and tool-call caps: ADR-0022.
- Documents: `docs/ARCHITECTURE.md` sections 4 and 9, `docs/SECURITY.md`
  sections 11 and 12, ADR-0002, ADR-0003, ADR-0020 (dependency evaluation of
  the `mcp` package: version 2.3.0, MIT, depends on `httpx2`).

## Reconsideration Conditions

- A remote MCP client needs access (write the HTTP transport ADR first).
- A tool beyond the five public catalog tools is proposed.
- The `mcp` SDK changes its licence, drops stdio, or pulls a different HTTP
  stack.
