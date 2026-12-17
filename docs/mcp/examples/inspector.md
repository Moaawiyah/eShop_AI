# MCP Inspector (placeholders only)

The Inspector is fetched on demand by `npx` (nothing is installed globally); the version below
is pinned so the command does not follow a moving `latest`. Put the values in your **shell
environment**, not on the command line, so they do not appear in the process list or shell
history. Never paste a real token into a file in this repository.

```bash
# In a shell whose history you do not keep (or read the values from a file with chmod 600):
export APP_ENV=development
export FEATURE_EXTERNAL_MCP=true
export MCP_ACCESS_TOKEN="<random-token-of-32-or-more-characters>"
export ESHOP_MCP_CLIENT_TOKEN="$MCP_ACCESS_TOKEN"
export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=<local-postgres-port>
export POSTGRES_DB=<local-database-name>
export MCP_POSTGRES_USER=eshop_mcp_reader
export MCP_POSTGRES_PASSWORD="<mcp-reader-role-password-from-your-local-env>"

cd <path-to-repository>/backend
npx @modelcontextprotocol/inspector@2.19.0 -- uv run python -m app.mcp_server
```

The server reads these variables from its environment (not verified against every Inspector release: if the server reports a refusal, check that the variable reached it). The Inspector UI listens on
localhost only; keep it that way. Check that **List Tools** shows exactly `search_products`,
`get_product`, `compare_products`, `list_categories` and `get_availability`.

Any client configuration file that holds the token or the database password (for example a
Claude Desktop config) contains secrets: keep it outside the repository and run
`chmod 600 <file>`.
