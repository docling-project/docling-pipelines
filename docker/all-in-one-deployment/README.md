# All-in-One Setup for Docling Pipelines

Single stack with the Docling Pipelines backend, Docling Serve, Ollama, OpenSearch, and PostgreSQL.

Run all commands from repository root.

> **Beta notice:** This deployment includes the Docling Pipelines web UI, which is **experimental and not yet production-ready**. The UI may change significantly between releases. For production workloads, use the CLI, Python API, or REST API directly.

## Prerequisites

- Docker Engine 20.10+
- Docker Compose v2.0+
- At least 6GB RAM available for containers

## Services

| Service | Port | Description |
|---------|------|-------------|
| **docpipe** | `127.0.0.1:8080` | Docling Pipelines API and UI |
| **bff** | internal (3001) | Backend-For-Frontend proxy |
| **postgres** | internal (5432) | PostgreSQL database |
| **docling-serve** | `127.0.0.1:5001` | Docling Serve document conversion |
| **ollama** | `127.0.0.1:11434` | Ollama LLM and embeddings service |
| **opensearch** | `127.0.0.1:9200` | OpenSearch vector database |

## Environment Variables

`JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_PASSWORD`, and `OPENSEARCH_PASSWORD` are required in `docker/all-in-one-deployment/.env`. The `POSTGRES_PASSWORD` and `OPENSEARCH_PASSWORD` values in `.env.example` are placeholders. Replace them with your own strong values.

## Ingesting Your Own Documents

Flows can only ingest from these paths inside the `docpipe` container:

- `/data` - the `docpipe-data` volume
- `/documents` - mounted read-only from `tests/fixtures/invoices`
- `/opt/app-root/src/sample_documents` - mounted read-only from `sample_documents`

To ingest other files, add a volume for them under `docpipe` in `docker-compose.yml` and add the container path to `DOCPIPE_INGEST_ALLOWED_PATHS`.

## Data Persistence

Data is stored in named Docker volumes: `docpipe-data`, `postgres-data`, `ollama-data`, and `opensearch-data`.

## Troubleshooting

### OpenSearch memory errors

The JVM heap is set to `-Xms512m -Xmx512m` in `docker-compose.yml`. Increase `OPENSEARCH_JAVA_OPTS` under the `opensearch` service, for example `-Xms1g -Xmx1g`.

### Port conflicts

Change the host side of the `ports:` mapping in `docker-compose.yml`, for example `"127.0.0.1:8081:8080"` for `docpipe`.

## Related Deployments

- [`Distributed`](../docker-compose.distributed.yml)
- [`OpenTelemetry`](../opentelemetry/README.md)
- [`OpenLineage`](../openlineage/README.md)
- [`Event streaming`](../event-streaming/README.md)

---

## 1. Install Dependencies

The password-hash step uses `bcrypt`, which comes with the project dependencies:

```bash
uv sync --extra dev
```

---

## 2. Setup Environment

Create the environment file:

```bash
cp -n docker/all-in-one-deployment/.env.example docker/all-in-one-deployment/.env
```

### Generate JWT Signing Secret

Paste the printed line into `docker/all-in-one-deployment/.env`:

```bash
python3 -c 'import secrets; print("JWT_SECRET_KEY=" + secrets.token_hex(32))'
```

### Generate Administrator Password Hash

Prompts for the password. Paste the printed line into `docker/all-in-one-deployment/.env`:

```bash
.venv/bin/python -c 'import bcrypt, getpass; h = bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode(); print("DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH=" + h.replace("$", "$$"))'
```

### PostgreSQL Password (WorkAround)

Environment substitution in `docling-pipelines-config.yaml` is not supported currently, so
`password: ${POSTGRES_PASSWORD}` is used as literal text.

For now, set `job_management.storage.config.password` to the value of `POSTGRES_PASSWORD` from
`docker/all-in-one-deployment/.env`.

---

## 3. Start Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

---

## 4. Pull Embedding Model

Pull required embeddings model in Ollama container:
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml \
  exec ollama ollama pull nomic-embed-text
```

---

## 5. Log In

Store the administrator password, then request a token:
```bash
read -rs ADMIN_PASSWORD
```

```bash
TOKEN=$(curl --fail-with-body -sS -X POST http://localhost:8080/auth/login \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$ADMIN_PASSWORD\"}" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
echo "TOKEN=${TOKEN:0:24}..."
```

---

## 6. Create & Run Flow

Uses the full Docker flow (`sample_flows/quickstart/docker_full_flow.json`):
`ingest_source` -> `extract_operator` -> `chunker` -> `embeddings` -> `vectordb`.

### Upload Flow Definition
```bash
FLOW_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/flows \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_full_flow.json \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["flow_id"])')
echo "FLOW_ID=$FLOW_ID"
```

### Trigger Job Run
```bash
JOB_RUN_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/job_runs \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"entity\":{\"job\":{\"asset_ref\":\"$FLOW_ID\"}}}" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["job_run_id"])')
echo "JOB_RUN_ID=$JOB_RUN_ID"
```

### Check Run Status
Repeat until status is `Completed`:
```bash
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
```

### Verify OpenSearch Documents
```bash
source docker/all-in-one-deployment/.env
curl --fail-with-body -sS -u "admin:$OPENSEARCH_PASSWORD" http://localhost:9200/docker-e2e-documents/_count
```

---

## 7. Stop Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down -v
```

---

## 8. Run the Sample Flow from the UI

### Start Stack
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml up --build -d
```

### Pull Embedding Model
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml \
  exec ollama ollama pull nomic-embed-text
```

### Open the UI

Browse to `http://localhost:8080/ui` and log in as `admin` with the password you hashed in Step 2.

### Create & Run the Sample Flow

1. On **Home**, click **Start** on the **Get started with sample data** tile.
2. The canvas opens with the pre-built pipeline for the new project `Default_Docling_Pipeline_Project` and flow `Sample_Ingestion_Flow_<timestamp>`.
3. Click **Run flow** in the canvas toolbar.
4. The flow run page opens and the run completes with all nodes green.

### Stop Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down -v
```
