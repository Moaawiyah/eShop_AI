# MCP Inspector (placeholders only)

The Inspector is fetched on demand by `npx` (nothing is installed globally). Export the values
in your shell first; never paste a real token into a file in this repository.

```bash
export TOKEN="<random-token-of-32-or-more-characters>"
cd <path-to-repository>/backend
npx @modelcontextprotocol/inspector \
  -e APP_ENV=development \
  -e FEATURE_EXTERNAL_MCP=true \
  -e MCP_ACCESS_TOKEN="$TOKEN" \
  -e ESHOP_MCP_CLIENT_TOKEN="$TOKEN" \
  -e POSTGRES_HOST=127.0.0.1 \
  -e POSTGRES_PORT=<local-postgres-port> \
  -e POSTGRES_DB=<local-database-name> \
  -e POSTGRES_USER=<application-role> \
  -e POSTGRES_PASSWORD=<application-role-password-from-your-local-env> \
  -- uv run python -m app.mcp_server
```

The Inspector UI listens on localhost only; keep it that way. Check that **List Tools** shows
exactly `search_products`, `get_product`, `compare_products`, `list_categories` and
`get_availability`.
