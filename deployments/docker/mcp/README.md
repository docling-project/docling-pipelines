# MCP Server Docker Setup (`docpipe.mcp`)

Run the packaged `docpipe.mcp` server (`python -m docpipe.mcp`, exposing the `greating` tool over `streamable-http` on port `8001` — or mounted at `/mcp` when running `docpipe.api.main:app` on port `8080`) in Docker and connect it to an AI coding agent (Cursor, Claude, VS Code, Bob) in either mode below.

Run all commands from the repository root.

---

## 1. Run with Auth Disabled (`DOCPIPE_MCP_OAUTH_ENABLED=false`)

Runs only the `docpipe` container (`--no-deps docpipe`) with no token checks.

### 1.1 Configure `.env` and Start Container

Write `deployments/docker/mcp/.env`:

```dotenv
DOCPIPE_MCP_OAUTH_ENABLED=false
```

Start only `docpipe`:

```bash
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml up --build -d --no-deps docpipe
```

### 1.2 Configure Your Agent

```json
{
  "mcpServers": {
    "docling-pipelines": {
      "url": "http://localhost:8001/mcp"
    }
  }
}
```

### 1.3 Trigger in Agent Chat

Ask the agent:

> Use the `greating` tool to greet me with the current date and time.

Expected tool output:

```text
Hello, world! Current date and time: 2026-12-17T...
```

### 1.4 Stop

```bash
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml down
```

---

## 2. Run with Keycloak (OAuth / OIDC via `jwks_uri`)

Full self-hosted OAuth setup (`docpipe` + `keycloak`, no internet or external subscription required).

### 2.1 Configure `.env` and Start Both Containers

```bash
cp -n deployments/docker/mcp/.env.example deployments/docker/mcp/.env
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml up --build -d
```

Wait until both `docpipe` and `keycloak` are healthy:

```bash
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml ps
```

### 2.2 Set Up Realm, Client & User in Keycloak

Open the Keycloak Admin Console at `http://localhost:8081` (use `localhost`, not `127.0.0.1`, so token `iss` matches `DOCPIPE_MCP_OAUTH_ISSUER_URL`; sign in with `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` from `.env`):

1. Create realm `docpipe`.
2. Create public OpenID Connect client `mcp-client` with redirect URI `http://localhost:*` (enable **Direct access grants** if using Option B below, and add an **Audience** protocol mapper for `mcp-client` in access tokens).
3. Create a user and set a password under **Credentials**.

### 2.3 Configure Your Agent

**Option A — OAuth auto-discovery (clients with browser OAuth support):**

```json
{
  "mcpServers": {
    "docling-pipelines": {
      "url": "http://localhost:8001/mcp"
    }
  }
}
```

When the agent connects, sign in with the Keycloak user you created.

**Option B — Pre-fetched Bearer token (clients without interactive OAuth):**

Fetch a token from Keycloak (requires **Direct access grants** enabled on `mcp-client`):

```bash
curl -sS -X POST http://localhost:8081/realms/docpipe/protocol/openid-connect/token \
  -d "grant_type=password" \
  -d "client_id=mcp-client" \
  -d "username=<YOUR_USER>" \
  -d "password=<YOUR_PASSWORD>" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])'
```

Add the printed token to your agent's MCP config:

```json
{
  "mcpServers": {
    "docling-pipelines": {
      "url": "http://localhost:8001/mcp",
      "headers": {
        "Authorization": "Bearer <PASTE_KEYCLOAK_TOKEN>"
      }
    }
  }
}
```

### 2.4 Trigger in Agent Chat

Ask the agent:

> Use the `greating` tool to greet me with the current date and time.

Expected tool output:

```text
Hello, world! Current date and time: 2026-12-17T...
```

### 2.5 Stop

```bash
docker compose --env-file deployments/docker/mcp/.env -f deployments/docker/mcp/docker-compose.yml down
```
