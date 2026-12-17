# Local MCP server for the public catalog (SHOP-073)

A local, optional Model Context Protocol server that lets a compatible MCP client (MCP
Inspector, Claude Desktop, any stdio client) read the **public** catalog. It is **disabled by
default**, speaks **stdio only** (no network port is opened) and must **never be exposed to the
public internet**. Decision record: [ADR-0021](../adr/0021-mcp-transport-and-exposure.md).

## What it serves

Exactly five read-only tools, the same registry and implementations as the shopping assistant:

| Tool | Purpose |
|---|---|
| `search_products` | Keyword search over active products with category, brand, price, availability and attribute filters (at most 20 cards per page). |
| `get_product` | Details and specifications of one active product by slug. |
| `compare_products` | Aligned specifications of two to four active products. |
| `list_categories` | The category tree. |
| `get_availability` | `in_stock`, `low_stock` or `out_of_stock` for one to four products. |

There are no account, cart, order, payment or admin tools, and no shell, HTTP, file or SQL
tools. Inactive products are never returned, prices are integer USD cents, availability is a
category and never a stock count, and customer data is not reachable. Inputs are closed
schemas (`additionalProperties: false`); calls time out after 5 seconds, outputs are
length-capped and sanitized, and product text is flagged `untrusted_text: true`.

## Launch

1. Run PostgreSQL and the migrated database as usual (`docs/DEVELOPMENT.md`). The server connects
   with its **own SELECT-only role** (below), never the application or migration role.
2. Create that role and generate its password. The value is never printed: write it straight into
   your ignored `.env` (do not overwrite an existing file; append the line):

   ```bash
   printf 'MCP_POSTGRES_USER=eshop_mcp_reader\nMCP_POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
   ```

   - New Compose volume: `docker compose up -d` creates the role (`deployment/docker/postgres/sql/mcp_role.sql`
     and `mcp_access.sql`) when `MCP_POSTGRES_PASSWORD` is set, and the `migrate` service grants it
     `SELECT` on the catalog relations (migration 0023).
   - Existing volume (the init script ran before): as the PostgreSQL superuser run `mcp_role.sql`
     (`psql -v mcp_user=eshop_mcp_reader -v mcp_password=... -f mcp_role.sql`) and, for each database,
     `mcp_access.sql` (`-v db=eshop -v mcp_user=eshop_mcp_reader`); then, from `backend/`,
     `uv run alembic downgrade 0022 && uv run alembic upgrade head` so the grants are applied (the
     migration grants only when the role exists).
3. Generate a token (at least 32 characters; it only gates this local process):

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

4. Put it in your ignored `.env` as `MCP_ACCESS_TOKEN` (or in your shell) together with
   `FEATURE_EXTERNAL_MCP=true` and `APP_ENV=development`.
5. The MCP client starts the server as a child process and must pass the **same** value as
   `ESHOP_MCP_CLIENT_TOKEN` in the environment it gives the child:

   ```bash
   cd backend
   FEATURE_EXTERNAL_MCP=true MCP_ACCESS_TOKEN="$TOKEN" ESHOP_MCP_CLIENT_TOKEN="$TOKEN" \
     uv run python -m app.mcp_server
   ```

   Running it by hand only waits for JSON-RPC lines on stdin; it is meant to be launched by a client.

The server refuses to start (exit code 2, one line on stderr, never the token) when the feature
flag is off, `APP_ENV` is not `development`, `MCP_ACCESS_TOKEN` is missing or shorter than 32
characters or fewer than 16 distinct characters (a repetitive token), `ESHOP_MCP_CLIENT_TOKEN` is missing, the two values differ (compared in constant
time with `hmac.compare_digest`), `MCP_POSTGRES_PASSWORD` is empty, `MCP_POSTGRES_USER` equals `POSTGRES_USER` or
`POSTGRES_MIGRATION_USER`, or its password equals the application or migration password.

## Connect a client

Ready-made placeholders (replace the `<...>` values locally, never commit them):

- [examples/claude-desktop.json](examples/claude-desktop.json): Claude Desktop style `mcpServers` snippet.
- [examples/generic-client.json](examples/generic-client.json): the same launch description for any stdio client.
- [examples/inspector.md](examples/inspector.md): MCP Inspector command.

Nothing in this repository registers the server with any client; you add the snippet yourself.
A client configuration file that contains the token or the database password holds secrets:
keep it outside the repository and make it readable by you only (`chmod 600 <file>`).
Verify that exactly five tools are listed.

## Limits and logging

- `MCP_EXTERNAL_CALLS_PER_MINUTE` (default 60): an in-process token bucket per server process
  with a burst cap of 10 calls, and at most 4 calls run at the same time.
  Every attempt counts, including denied and invalid ones; excess calls get the typed error
  `rate_limited`. In-process is deliberate: one stdio process has one client, and it needs no Redis.
- Every call is audited (tool name, caller kind `external_mcp`, outcome, latency) in the
  registry audit log and as a structured log line `mcp_tool_call` on **stderr**. Arguments and
  results are never logged. Stdout is reserved for the protocol.
- Errors reach the client as `code: safe message` (`invalid_input`, `unknown_tool`,
  `rate_limited`, `product_not_found`, `tool_failed`); no SQL, stack trace or credential. An
  unexpected crash prints only the exception type to stderr and exits with code 1.

## Security notes

- **Local stdio only.** The process boundary (same operating-system user, no listener) is the
  transport boundary. Do not wrap it in a network proxy or tunnel. HTTP or SSE transport is out
  of scope until a separate ADR defines authentication and limits (ADR-0021 decision 5).
- **The token is a launch gate, not a security boundary.** Both copies sit in the same process
  environment, so the real boundary is the operating-system user: anyone who can read that
  environment or run the process as you already has the same access. The token only stops an
  accidental or foreign launch and grants the anonymous public catalog caller. Both copies live in environments (your `.env` and
  the client's configuration), never in the repository, an image or a log. Rotate it by
  generating a new one.
- **Authorization is per call and server-side**: the tool must be on the fixed `external_mcp`
  allow-list (the five tools; configuration cannot widen it) and the caller scope is public.
- **Tool output is untrusted data** for whatever model the client uses. Product text can come
  from imports; the server strips control characters and delimiter strings and caps lengths, but
  a client must still treat results as data, not instructions.
- **Database access** uses the dedicated role `MCP_POSTGRES_USER` (default `eshop_mcp_reader`):
  `LOGIN` only (no superuser, createdb, createrole or replication), `default_transaction_read_only=on`
  and a 5 second statement timeout as role settings, `CONNECT` and `USAGE` on the `public` schema, and
  `SELECT` on exactly `products`, `brands`, `categories`, `category_attributes`, `product_specs`,
  `product_images`, `product_reviews` and the view `product_availability`. Availability comes from
  that view (category only), so the role cannot read `inventory_items` or any exact stock count, and
  it cannot read users, orders, carts, payments, audit events, jobs, imports or notifications.
  The process also opens its sessions read-only. Credentials are never part of any tool output.
- A third-party model connected to this server sees only public catalog data.
