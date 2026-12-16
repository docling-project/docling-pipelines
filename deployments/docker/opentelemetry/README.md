# OpenTelemetry Setup for Docling Pipelines

Single OTLP pipeline for traces, metrics, and Grafana visualization using Docling Pipelines backend.

Run all commands from repository root.

---

## 1. Setup & Start Stack

```bash
cp -n deployments/docker/opentelemetry/.env.example deployments/docker/opentelemetry/.env
docker compose --env-file deployments/docker/opentelemetry/.env -f deployments/docker/opentelemetry/docker-compose.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

---

## 2. Pull Embedding Model

Pull required embeddings model in Ollama container:
```bash
docker compose --env-file deployments/docker/opentelemetry/.env -f deployments/docker/opentelemetry/docker-compose.yml \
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
source deployments/docker/opentelemetry/.env
curl --fail-with-body -sS -u "admin:$OPENSEARCH_PASSWORD" http://localhost:9200/docker-full-flow/_count
```

---

## 4. View Traces in Jaeger UI

1. Open `http://localhost:16686` in browser.
2. Under **Service**, select `docling-pipelines`.
3. Click **Find Traces**.
4. Click any trace (`POST /api/v1/job_runs` or operator execution) to inspect the span waterfall and timing.

---

## 5. View Metrics in Prometheus UI

1. Open `http://localhost:9090` in browser.
2. In expression bar, enter:
   ```promql
   operator_execution_duration_milliseconds_count
   ```
3. Click **Execute**, then switch to **Graph** view.

> [!NOTE]
> Metrics export on a 60-second flush interval. Allow up to 1 minute after flow completion for data points to appear.

---

## 6. View in Grafana

> [!IMPORTANT]
> **Do not upgrade Jaeger beyond `2.20.0` until Grafana supports `/api/v3`.**  
> Jaeger `2.21+` removed legacy `/api/services` endpoints in favor of `/api/v3/*`. Grafana's Jaeger data source plugin still calls `/api/services`, returning 404 and breaking service dropdowns. Keep Jaeger pinned to `2.20.0` for Grafana integration.

1. Open `http://localhost:3000` (anonymous access enabled).
2. Click **Explore** in left navigation bar.
3. **Traces**:
   - Select datasource **Jaeger**.
   - Under **Query type**, click **Search**.
   - Select service `docling-pipelines` and click **Run query**.
4. **Metrics**:
   - Select datasource **Prometheus**.
   - In **Builder** mode: click **Select metric** → pick `operator_execution_duration_milliseconds_count`.
   - Click **Run query**.

---

## 7. Stop Stack

```bash
docker compose --env-file deployments/docker/opentelemetry/.env -f deployments/docker/opentelemetry/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file deployments/docker/opentelemetry/.env -f deployments/docker/opentelemetry/docker-compose.yml down -v
```
