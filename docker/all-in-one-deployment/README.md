# All-in-One Setup for Docling Pipelines

Single stack with the Docling Pipelines backend and web UI, Docling Serve, Ollama, OpenSearch, and PostgreSQL.

> **Beta Notice:** This deployment includes the Docling Pipelines web UI, which is **experimental and not yet production-ready**. For production workloads, use the CLI, Python API, or REST API directly.

## Prerequisites

- Docker Engine 24.0+
- Docker Compose 2.24+
- uv 0.13+
- At least 6GB RAM available for containers

## Services

| Service | Port | Description |
|---------|------|-------------|
| **docpipe** | `127.0.0.1:8080` | Docling Pipelines API and UI |
| **bff** | internal (3001) | Backend-For-Frontend proxy |
| **postgres** | internal (5432) | PostgreSQL database |
| **docling-serve** | `127.0.0.1:5001` | Docling Serve document conversion |
| **ollama** | `127.0.0.1:11434` | Ollama model service  |
| **opensearch** | `127.0.0.1:9200` | OpenSearch vector database |

## Environment Variables

`JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_PASSWORD`, and `OPENSEARCH_PASSWORD` are required in `docker/all-in-one-deployment/.env`. All four are empty in `.env.example`, and Compose refuses to start until each one is set.

Wrap every value in single quotes. Docker Compose and bash (`source .env`) both read single-quoted values literally, so the same file works for either. Do not use a single quote inside a value.

### OpenSearch Password

`OPENSEARCH_PASSWORD` must be at least 8 characters with an upper-case letter, a lower-case letter, a digit and a special character. It must also not be easy to guess, so a common pattern such as `Password1!` can also be rejected.

### PostgreSQL Password

`POSTGRES_PASSWORD` must be non-empty. The below rules apply to `POSTGRES_PASSWORD` for now and will be removed from this document once fixed.

1. **Restriction:** do not use `@` or `%` in the password. They break the PostgreSQL connection.
2. **Workaround:** `docker/all-in-one-deployment/config/docling-pipelines-config.yaml` does not substitute `${POSTGRES_PASSWORD}`. Set `job_management.storage.config.password` to the `POSTGRES_PASSWORD` value from `docker/all-in-one-deployment/.env`, wrapped in double quotes.

### SeaweedFS Secret Key

`SEAWEEDFS_SECRET_KEY` (distributed setup only) must be non-empty. The below rule applies to `SEAWEEDFS_SECRET_KEY` for now and will be removed from this document once fixed.

1. **Workaround:** `sample_flows/quickstart/docker_distributed_full_flow.json` does not substitute `${SEAWEEDFS_SECRET_KEY}`. Set `global_config.prefect.batch_execution.batch_storage.secret_access_key` to the `SEAWEEDFS_SECRET_KEY` value from `docker/all-in-one-deployment/.env`, wrapped in double quotes.

## Data Persistence

Data is stored in named Docker volumes:

| Volume | Contents |
|--------|----------|
| `docpipe-data` | Job run reports, flow definition snapshots, intermediate job run data, projects, and the Hugging Face model cache |
| `postgres-data` | Flows, job runs, incremental metadata, document sets, and document libraries |
| `ollama-data` | Ollama models, including `nomic-embed-text` |
| `opensearch-data` | OpenSearch indexes with the document chunks and embeddings |

## Troubleshooting

### OpenSearch Heap Size

The JVM heap is set to `-Xms512m -Xmx512m` in `docker-compose.yml`. To change it, edit `OPENSEARCH_JAVA_OPTS` under the `opensearch` service, for example `-Xms1g -Xmx1g`.

### Port Conflicts

Change the host side of the `ports:` mapping in `docker-compose.yml`, for example `"127.0.0.1:8081:8080"` for `docpipe`.

## Related Deployments

- [`Distributed`](#docker-setup-for-docling-pipelines---distributed)
- [`OpenTelemetry`](../opentelemetry/README.md)
- [`OpenLineage`](../openlineage/README.md)
- [`Event streaming`](../event-streaming/README.md)

---

# Docker Setup for Docling Pipelines

Flows run inside the `docpipe` container. Run all commands from the repository root.

## 1. Setup Environment

Create the environment file:

```bash
cp -n docker/all-in-one-deployment/.env.example docker/all-in-one-deployment/.env
```

### Generate JWT Signing Secret

Replace the `JWT_SECRET_KEY` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
python3 -c 'import secrets; print("JWT_SECRET_KEY=\x27" + secrets.token_hex(32) + "\x27")'
```

### Generate Administrator Password Hash

Prompts for the password. Replace the `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
uv run --no-project --with bcrypt python3 -c 'import bcrypt, getpass; print("DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH=\x27" + bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode() + "\x27")'
```

---

## 2. Start Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

---

## 3. Run the Sample Flow with the API

### Log In

Store the administrator password, then request a token:
```bash
read -rs ADMIN_PASSWORD
```

```bash
TOKEN=$(ADMIN_PASSWORD="$ADMIN_PASSWORD" python3 -c 'import json, os; print(json.dumps({"username": "admin", "password": os.environ["ADMIN_PASSWORD"]}))' \
  | curl --fail-with-body -sS -X POST http://localhost:8080/auth/login \
    -H 'Content-Type: application/json' -d @- \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
echo "TOKEN=${TOKEN:0:24}..."
```

### Upload Flow Definition

Uses the full Docker flow (`sample_flows/quickstart/docker_full_flow.json`):
`ingest_source` -> `extract_operator` -> `chunker` -> `embeddings` -> `vectordb`.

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
Repeat until `status` is `Completed`. `Failed`, `Canceled` and `Aborted` are final failures:
```bash
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
```

### Verify OpenSearch Documents
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml \
  exec opensearch sh -c 'curl --fail-with-body -sS -u "admin:$OPENSEARCH_INITIAL_ADMIN_PASSWORD" http://localhost:9200/docker-e2e-documents/_count'
```

---

## 4. Run the Sample Flow from the UI

### Open the UI

Browse to `http://localhost:8080/ui` and log in as `admin` with the password you hashed in Step 1.

### Create & Run the Sample Flow

1. On **Home**, click **Start** on the **Get started with sample data** tile.
2. The canvas opens with the pre-built pipeline in project `Default_Docling_Pipeline_Project`, in a flow named `Sample_Ingestion_Flow_<timestamp>`.
3. Click **Run flow** in the canvas toolbar.
4. The flow run page opens and the run completes with all nodes green.

---

## 5. Stop Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml down -v
```

---

## 6. Ingest Your Own Documents

1. Copy your documents into a folder on your machine, for example `/home/user/custom-documents`.
2. In `docker/all-in-one-deployment/docker-compose.yml`, under `docpipe` > `volumes`, add the line:
   ```yaml
   - /home/user/custom-documents:/custom-documents:ro
   ```
3. In the same file, add `/custom-documents` to the end of `DOCPIPE_INGEST_ALLOWED_PATHS`, separated by a comma:
   ```yaml
   DOCPIPE_INGEST_ALLOWED_PATHS: /data,/documents,/opt/app-root/src/sample_documents,/custom-documents
   ```
4. Restart the stack:
   ```bash
   docker compose --env-file docker/all-in-one-deployment/.env -f docker/all-in-one-deployment/docker-compose.yml up -d
   ```
5. In your flow's `ingest_source` node, set `provider_config.paths` to `["/custom-documents"]`.

---

# Docker Setup for Docling Pipelines - Distributed

Adds a Prefect server, two Prefect workers, and SeaweedFS to the stack, so flow batches run on the workers instead of inside the `docpipe` container. Run all commands from the repository root.

## 1. Setup Environment

Create the environment file:

```bash
cp -n docker/all-in-one-deployment/.env.example docker/all-in-one-deployment/.env
```

### Generate JWT Signing Secret

Replace the `JWT_SECRET_KEY` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
python3 -c 'import secrets; print("JWT_SECRET_KEY=\x27" + secrets.token_hex(32) + "\x27")'
```

### Generate Administrator Password Hash

Prompts for the password. Replace the `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
uv run --no-project --with bcrypt python3 -c 'import bcrypt, getpass; print("DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH=\x27" + bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode() + "\x27")'
```

---

## 2. Start Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env \
  -f docker/all-in-one-deployment/docker-compose.yml \
  -f docker/all-in-one-deployment/docker-compose.distributed.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

Open the Prefect UI at `http://localhost:4200`. Under **Work Pools**, `docpipe-pool` shows two workers once they are up.

---

## 3. Run the Sample Flow with the API

### Log In

Store the administrator password, then request a token:
```bash
read -rs ADMIN_PASSWORD
```

```bash
TOKEN=$(ADMIN_PASSWORD="$ADMIN_PASSWORD" python3 -c 'import json, os; print(json.dumps({"username": "admin", "password": os.environ["ADMIN_PASSWORD"]}))' \
  | curl --fail-with-body -sS -X POST http://localhost:8080/auth/login \
    -H 'Content-Type: application/json' -d @- \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
echo "TOKEN=${TOKEN:0:24}..."
```

### Upload Flow Definition

Uses the distributed Docker flow (`sample_flows/quickstart/docker_distributed_full_flow.json`):
`ingest_source` -> `extract_operator` -> `chunker` -> `embeddings` -> `vectordb`, with batches run on the workers.

```bash
FLOW_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/flows \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_distributed_full_flow.json \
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
Repeat until `status` is `Completed`. `Failed`, `Canceled` and `Aborted` are final failures:
```bash
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
```

### Verify Workers

Open the Prefect UI at `http://localhost:4200` and check that the batch runs under **Runs** are completed. Or check the worker logs:
```bash
docker compose --env-file docker/all-in-one-deployment/.env \
  -f docker/all-in-one-deployment/docker-compose.yml \
  -f docker/all-in-one-deployment/docker-compose.distributed.yml logs prefect-worker
```

### Verify OpenSearch Documents
```bash
docker compose --env-file docker/all-in-one-deployment/.env \
  -f docker/all-in-one-deployment/docker-compose.yml \
  -f docker/all-in-one-deployment/docker-compose.distributed.yml \
  exec opensearch sh -c 'curl --fail-with-body -sS -u "admin:$OPENSEARCH_INITIAL_ADMIN_PASSWORD" http://localhost:9200/docker-e2e-documents/_count'
```

---

## 4. Stop Stack

```bash
docker compose --env-file docker/all-in-one-deployment/.env \
  -f docker/all-in-one-deployment/docker-compose.yml \
  -f docker/all-in-one-deployment/docker-compose.distributed.yml down
```

Add `-v` to delete persistent data volumes, including the SeaweedFS data:
```bash
docker compose --env-file docker/all-in-one-deployment/.env \
  -f docker/all-in-one-deployment/docker-compose.yml \
  -f docker/all-in-one-deployment/docker-compose.distributed.yml down -v
```
