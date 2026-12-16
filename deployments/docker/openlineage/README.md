# OpenLineage Setup for Docling Pipelines

Single OpenLineage pipeline for tracking flow runs, operator runs, and dataset lineage in Marquez using the Docling Pipelines backend.

Run all commands from repository root.

---

## 1. Setup & Start Stack

```bash
cp -n deployments/docker/openlineage/.env.example deployments/docker/openlineage/.env
docker compose --env-file deployments/docker/openlineage/.env -f deployments/docker/openlineage/docker-compose.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

---

## 2. Pull Embedding Model

Pull required embeddings model in Ollama container:
```bash
docker compose --env-file deployments/docker/openlineage/.env -f deployments/docker/openlineage/docker-compose.yml \
  exec ollama ollama pull nomic-embed-text
```

---

## 3. Create & Run Flow

Uses the full Docker flow (`../../../sample_flows/quickstart/docker_full_flow.json`):
`ingest_source` -> `extract_operator` -> `chunker` -> `embeddings` -> `vectordb`.

### Upload Flow Definition
```bash
FLOW_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/flows \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_full_flow.json \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["flow_id"])')
echo "FLOW_ID=$FLOW_ID"
```

### Trigger Job Run
```bash
JOB_RUN_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/job_runs \
  -H 'Content-Type: application/json' \
  -d "{\"entity\":{\"job\":{\"asset_ref\":\"$FLOW_ID\"}}}" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["job_run_id"])')
echo "JOB_RUN_ID=$JOB_RUN_ID"
```

### Check Run Status
Repeat until status is `Completed`:
```bash
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" | python3 -m json.tool
```

### Verify OpenSearch Documents
```bash
source deployments/docker/openlineage/.env
curl --fail-with-body -sS -u "admin:$OPENSEARCH_PASSWORD" http://localhost:9200/docker-full-flow/_count
```

---

## 4. View Lineage in Marquez UI

1. Open `http://localhost:3030` and go to **Jobs**.
2. Open `docker-full-flow` in the `docpipe` namespace.

---

## 5. Stop Stack

```bash
docker compose --env-file deployments/docker/openlineage/.env -f deployments/docker/openlineage/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file deployments/docker/openlineage/.env -f deployments/docker/openlineage/docker-compose.yml down -v
```
