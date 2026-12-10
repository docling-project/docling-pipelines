# All-in-One Setup for Docling Pipelines

Single stack with the Docling Pipelines backend and web UI, Docling Serve, Ollama, OpenSearch, and PostgreSQL.

This README covers the All-in-One deployment and its All-in-One Distributed deployment variant. Both share the same Compose base and the same environment file:

| Deployment | Compose files | Steps |
|------------|---------------|-------|
| All-in-One | `docker-compose.yml` | [All-in-One Docker Setup](#all-in-one-docker-setup) |
| All-in-One Distributed | `docker-compose.yml` + `docker-compose.distributed.yml` | [All-in-One Distributed Setup](#all-in-one-distributed-setup) |

> **Beta Notice:** This deployment includes the Docling Pipelines web UI, which is **experimental and not yet production-ready**. For production workloads, use the CLI, Python API, or REST API directly.

## Services

| Service | Host address | Deployment | Description |
|---------|--------------|------------|-------------|
| **docpipe** | `127.0.0.1:8080` | all-in-one and distributed | Docling Pipelines API and UI. The exposed port serves the REST API, the web UI, and the health check. |
| **bff** | not exposed | all-in-one and distributed | Backend-For-Frontend proxy between the web UI and the API. |
| **postgres** | not exposed | all-in-one and distributed | PostgreSQL database for flows, job runs, incremental metadata, and document libraries. |
| **docling-serve** | not exposed | all-in-one and distributed | Docling Serve document conversion and remote hybrid chunking, used by the extract operator and the chunker. |
| **ollama** | `127.0.0.1:11434` | all-in-one and distributed | Ollama model service. The exposed port serves the OpenAI-compatible API that flows run from the host. |
| **opensearch** | `127.0.0.1:9200` | all-in-one and distributed | OpenSearch vector database. The exposed port serves the REST API for queries and index inspection. |
| **prefect-server** | `127.0.0.1:4200` | distributed only | Prefect API and UI. The exposed port serves the Prefect UI and the API the work pool polls. |
| **prefect-worker** | not exposed | distributed only | Two workers polling the `docpipe-pool` work pool and executing the batch subflows. |
| **seaweedfs** | not exposed | distributed only | S3-compatible storage holding the staged batch parquet files in the `docpipe-batches` bucket. |

## Data Persistence

Data is stored in named Docker volumes:

| Volume | Deployment | Contents |
|--------|------------|----------|
| `docpipe-data` | all-in-one and distributed | Job run reports, flow definition snapshots, intermediate job run data, projects, and the Hugging Face model cache |
| `postgres-data` | all-in-one and distributed | Flows, job runs, incremental metadata, document sets, and document libraries |
| `ollama-data` | all-in-one and distributed | Ollama models, including `nomic-embed-text` |
| `opensearch-data` | all-in-one and distributed | OpenSearch indexes with the document chunks and embeddings |
| `seaweedfs-data` | distributed only | Staged batch parquet files in the `docpipe-batches` bucket |

## Troubleshooting

### OpenSearch Heap Size

The JVM heap is set to `-Xms512m -Xmx512m` in `docker-compose.yml`. To change it, edit `OPENSEARCH_JAVA_OPTS` under the `opensearch` service, for example `-Xms1g -Xmx1g`.

### Port Conflicts

Change the host side of the `ports:` mapping in `docker-compose.yml`, for example `"127.0.0.1:8081:8080"` for `docpipe`.

## Related Deployments

- [All-in-One](#all-in-one-docker-setup)
- [All-in-One Distributed](#all-in-one-distributed-setup)
- [OpenTelemetry](../opentelemetry/README.md)
- [OpenLineage](../openlineage/README.md)
- [Event streaming](../event-streaming/README.md)

---

## Ingest Your Own Documents

Ingest runs in the `docpipe` container for both deployments, so the volume and the allowed path below go in `docker-compose.yml`.

1. Copy your documents into a folder on your machine, for example `/home/user/custom-documents`.
2. In `docker/all-in-one-deployment/docker-compose.yml`, under `docpipe` > `volumes`, add the line:
   ```yaml
   - /home/user/custom-documents:/custom-documents:ro
   ```
3. In the same file, add `/custom-documents` to the end of `DOCPIPE_INGEST_ALLOWED_PATHS`, separated by a comma:
   ```yaml
   DOCPIPE_INGEST_ALLOWED_PATHS: /data,/documents,/opt/app-root/src/sample_documents,/custom-documents
   ```
4. In your flow's `ingest_source` node, set `provider_config.paths` to `["/custom-documents"]`.

---

# Environment Setup

## Prerequisites

- Docker Engine 24.0+
- Docker Compose 2.24+
- uv 0.13+
- At least 6GB RAM available for containers

Both deployments read the same environment file, `docker/all-in-one-deployment/.env`.

| Variable | Required by |
|----------|-------------|
| `JWT_SECRET_KEY` | all-in-one and distributed |
| `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` | all-in-one and distributed |
| `POSTGRES_PASSWORD` | all-in-one and distributed |
| `OPENSEARCH_PASSWORD` | all-in-one and distributed |
| `SEAWEEDFS_SECRET_KEY` | distributed only |

`.env.example` ships with every value empty. Fill in each value the table marks for your deployment before starting the stack.

Wrap every value in single quotes. Docker Compose and bash (`source .env`) both read single-quoted values literally, so the same file works for either. Values must not contain single quotes.

## 1. Create the Environment File

```bash
cp -n docker/all-in-one-deployment/.env.example docker/all-in-one-deployment/.env
```

## 2. Generate JWT Signing Secret

Replace the `JWT_SECRET_KEY` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
python3 -c 'import secrets; print("JWT_SECRET_KEY=\x27" + secrets.token_hex(32) + "\x27")'
```

## 3. Generate Administrator Password Hash

Prompts for the password. Replace the `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` line in `docker/all-in-one-deployment/.env` with the printed line:

```bash
uv run --no-project --with bcrypt python3 -c 'import bcrypt, getpass; print("DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH=\x27" + bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode() + "\x27")'
```

## 4. Set the PostgreSQL Password

Set `POSTGRES_PASSWORD` in `docker/all-in-one-deployment/.env`.

**Requirements**

- Must be non-empty.
- Must not contain `@`. It splits the connection URL at the wrong place, so the host is misread.
- Must not contain `%`. It breaks the migration configuration, which runs at startup.

> **Note:** `docker/all-in-one-deployment/config/docling-pipelines-config.yaml` does not expand `${POSTGRES_PASSWORD}`, because environment resolution is temporarily unavailable for the config file.
>
> **Workaround:** set `job_management.storage.config.password` in the config file to the `POSTGRES_PASSWORD` value from `docker/all-in-one-deployment/.env`, wrapped in double quotes.

## 5. Set the OpenSearch Password

Set `OPENSEARCH_PASSWORD` in `docker/all-in-one-deployment/.env`.

**Requirements**

- At least 8 characters.
- At least one upper-case letter.
- At least one lower-case letter.
- At least one digit.
- At least one special character.

## 6. Set the SeaweedFS Secret Key

Set `SEAWEEDFS_SECRET_KEY` in `docker/all-in-one-deployment/.env`.

**Requirements**

- Must be non-empty.
- Must not contain `"` or `\`. The value is written into a flow JSON file, where both need escaping.

> **Note:** `sample_flows/quickstart/docker_distributed_full_flow.json` does not expand `${SEAWEEDFS_SECRET_KEY}`, because environment resolution is temporarily unavailable for the flow definition.
>
> **Workaround:** set `global_config.prefect.batch_execution.batch_storage.secret_access_key` in the flow definition to the `SEAWEEDFS_SECRET_KEY` value from `docker/all-in-one-deployment/.env`, wrapped in double quotes.

---

# All-in-One Docker Setup

Flows run inside the `docpipe` container. Run all commands from the repository root.

## 1. Setup Environment

Create and fill `docker/all-in-one-deployment/.env` as described in [Environment Setup](#environment-setup).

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

# All-in-One Distributed Setup

Adds a Prefect server, two Prefect workers, and SeaweedFS to the stack, so flow batches run on the workers instead of inside the `docpipe` container. Run all commands from the repository root.

## 1. Setup Environment

Create and fill `docker/all-in-one-deployment/.env` as described in [Environment Setup](#environment-setup), including `SEAWEEDFS_SECRET_KEY`. Replace the `secret_access_key` placeholder in `sample_flows/quickstart/docker_distributed_full_flow.json` with that value before uploading the flow.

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
