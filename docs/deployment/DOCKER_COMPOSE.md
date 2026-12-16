# Run Docling Pipelines with Docker Compose

Run all commands from repo root.

## Prerequisites

- Docker Engine 24.0+ and Docker Compose 2.24+; the Docker daemon must be running.
- At least 6 GB of RAM available for containers.
- Internet access to build images and download the embedding model.

## Step 0: Setup Environment

Set `OPENSEARCH_PASSWORD` in each terminal before running Docker Compose commands:

```bash
export OPENSEARCH_PASSWORD='MyStrongPass@123' # pragma: allowlist secret
```

Authentication is on by default, so also set a signing secret of at least 32 random characters:

```bash
export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

Sign-in needs at least one login method: LDAP, an OIDC provider, or the bootstrap administrator
(`DOCPIPE_AUTH_BOOTSTRAP_USERNAME` and `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, a bcrypt hash that you supply; no
default is shipped). See the [Authentication and Authorization Guide](../guides/AUTHENTICATION_AND_AUTHORIZATION_GUIDE.md).
To run without authentication on a local, trusted machine, set `DOCPIPE_AUTH_ENABLED=false` instead.

## Step 1: Verify Configuration

```bash
docker compose -f deployments/docker/docker-compose.yml config --quiet
```

## Step 2: Build Image

```bash
docker compose -f deployments/docker/docker-compose.yml build
```

or, for a GPU build, use:

```bash
# docker compose -f deployments/docker/docker-compose.yml build --build-arg BUILD_PROFILE=gpu
```

For pipelines that use Docling Serve for extraction and chunking, build the slim image.

```bash
docker compose -f deployments/docker/docker-compose.yml build --build-arg BUILD_PROFILE=slim
```

## Step 3: Start Application

```bash
docker compose -f deployments/docker/docker-compose.yml up -d --no-build
```

### Check application health:

```bash
docker compose -f deployments/docker/docker-compose.yml ps
curl --fail http://localhost:8080/health
```

### View API logs (optional)

In a separate terminal, run this command to follow the API logs. Press `Ctrl+C` to stop the stream.

```bash
docker compose -f deployments/docker/docker-compose.yml logs -f docpipe
```

### View BFF logs (optional)

In a separate terminal, run this command to follow BFF logs. Press `Ctrl+C` to stop the stream.

```bash
docker compose -f deployments/docker/docker-compose.yml logs -f bff
```

API docs: `http://localhost:8080/api/v1/docs`.

## Step 4: API: Run a sample flow

Pull the embedding model:

```bash
docker compose -f deployments/docker/docker-compose.yml exec ollama ollama pull nomic-embed-text
```

Upload the sample flow and use `python3` to capture and print the returned Flow ID:

```bash
FLOW_ID=$(curl --fail-with-body -sS \
  -X POST http://localhost:8080/api/v1/flows \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_full_flow.json \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["flow_id"])')
printf 'FLOW_ID=%s\n' "$FLOW_ID"
```

Start the Job Run in the same terminal using the captured Flow ID:

```bash
curl --fail-with-body -sS \
  -X POST http://localhost:8080/api/v1/job_runs \
  -H 'Content-Type: application/json' \
  -d "{\"entity\":{\"job\":{\"asset_ref\":\"${FLOW_ID:?Run the flow upload command first}\"}}}"
```

## Step 5: UI: Run sample flow

1. Open the UI: `http://localhost:8080/ui/home`.
2. Click **Start** on **Get started with sample data**. The sample flow opens in the canvas.
3. Click **Run flow** in the canvas to run it and view its progress and results.

## Stop the stack

```bash
docker compose -f deployments/docker/docker-compose.yml down
```

Named data volumes are retained. Add `-v` to remove them.
