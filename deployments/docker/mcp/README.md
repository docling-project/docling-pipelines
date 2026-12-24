# MCP Server Docker Setup (`docpipe.mcp`)

Run `python -m docpipe.mcp` over Streamable HTTP on port `8001` (or mounted at `/mcp` via `docpipe.api.main:app` on port `8080`). Run commands from the repository root.

For browser-based MCP clients (such as MCP Inspector) hitting FastAPI's `/mcp`, add the browser origin to both `CORS_ORIGINS` and `DOCPIPE_MCP_ALLOWED_ORIGINS`.

## 1. Local Dev (Auth Disabled)

```bash
echo "DOCPIPE_AUTH_ENABLED=false" > deployments/docker/mcp/.env
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml up --build -d --no-deps docpipe
```

Point your MCP client at `http://localhost:8001/mcp` and invoke the `greeting` tool.

## 2. Self-Hosted Keycloak (OAuth / OIDC)

```bash
cp -n deployments/docker/mcp/.env.example deployments/docker/mcp/.env
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml up --build -d
```

Open `http://localhost:8081` (use `localhost` so `iss` matches `DOCPIPE_MCP_OAUTH_ISSUER_URL`; sign in with `KC_BOOTSTRAP_ADMIN_USERNAME` / `KC_BOOTSTRAP_ADMIN_PASSWORD` from `.env`):

1. Create realm `docpipe`.
2. Create public OIDC client `mcp-client` with redirect URI `http://localhost:*` and an **Audience** mapper for `mcp-client` (enable **Direct access grants** if fetching tokens via `curl`).
3. Create a user with a password under **Credentials**.

Connect your MCP client to `http://localhost:8001/mcp` via browser OAuth discovery, or pass a pre-fetched token:

```bash
curl -sS -X POST http://localhost:8081/realms/docpipe/protocol/openid-connect/token \
  -d "grant_type=password" -d "client_id=mcp-client" \
  -d "username=<USER>" -d "password=<PASSWORD>" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])'
```

```json
{
  "mcpServers": {
    "docling-pipelines": {
      "url": "http://localhost:8001/mcp",
      "headers": { "Authorization": "Bearer <TOKEN>" }
    }
  }
}
```

## Stop

```bash
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml down
```
