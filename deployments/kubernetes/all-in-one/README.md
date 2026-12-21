# All-in-One Setup for Docling Pipelines on Kubernetes

Single-pod Docling Pipelines deployment with the backend and web UI, Docling Serve, Ollama, OpenSearch, and PostgreSQL — mirroring the [All-in-One Docker Setup](../../docker/all-in-one-deployment/README.md).

> **Beta Notice:** This deployment includes the Docling Pipelines web UI, which is **experimental and not yet production-ready**. For production workloads, use the CLI, Python API, or REST API directly.

## Services

| Service | Cluster address | Local access | Description |
|---------|-----------------|--------------|-------------|
| **docpipe** | `docpipe:8080` | `127.0.0.1:8080` (via `port-forward`) | Docling Pipelines API and web UI (`/ui`). Serves the REST API, the web UI, and the health check. |
| **bff** | `localhost:3001` (sidecar) | not exposed | Backend-For-Frontend sidecar container inside the `docpipe` pod. |
| **postgres** | `postgres:5432` | not exposed | PostgreSQL database for flows, job runs, incremental metadata, and document libraries. |
| **docling-serve** | `docling-serve:5001` | not exposed | Docling Serve document conversion and remote hybrid chunking. |
| **ollama** | `ollama:11434` | not exposed | Ollama model service (with `ollama-init` Job pulling `nomic-embed-text`). |
| **opensearch** | `opensearch:9200` | not exposed | OpenSearch vector database for document chunks and embeddings. |

## Data Persistence

Data is stored in PersistentVolumeClaims:

| PVC | Size | Contents |
|-----|------|----------|
| `docpipe-data` | `5Gi` | Job run reports, flow definition snapshots, projects, custom operators, and the Hugging Face model cache |
| `postgres-data` | `2Gi` | Flows, job runs, incremental metadata, document sets, and document libraries |
| `ollama-data` | `5Gi` | Ollama models, including `nomic-embed-text` |
| `opensearch-data` | `5Gi` | OpenSearch indexes with the document chunks and embeddings |

---

# Environment Setup

## Prerequisites

- Kubernetes cluster with `kubectl` configured and a default StorageClass
- Docker CLI (`docker`) for building images
- uv 0.13+
- At least 8GB RAM and 4 CPUs available in the cluster

Secrets are read from `deployments/kubernetes/all-in-one/.env`.

| Variable | Required by |
|----------|-------------|
| `JWT_SECRET_KEY` | `docpipe` |
| `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` | `docpipe` |
| `POSTGRES_PASSWORD` | `postgres` and `docpipe-config` |
| `OPENSEARCH_PASSWORD` | `opensearch` and `docpipe` |

Wrap every value in single quotes so `source .env` reads `$` literally. Values must not contain single quotes.

## 1. Create the Environment File

```bash
cp -n deployments/kubernetes/all-in-one/.env.example deployments/kubernetes/all-in-one/.env
```

## 2. Generate JWT Signing Secret

Replace the `JWT_SECRET_KEY` line in `deployments/kubernetes/all-in-one/.env` with the printed line:

```bash
python3 -c 'import secrets; print("JWT_SECRET_KEY=\x27" + secrets.token_hex(32) + "\x27")'
```

## 3. Generate Administrator Password Hash

Prompts for the password. Replace the `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH` line in `deployments/kubernetes/all-in-one/.env` with the printed line:

```bash
uv run --no-project --with bcrypt python3 -c 'import bcrypt, getpass; print("DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH=\x27" + bcrypt.hashpw(getpass.getpass().encode(), bcrypt.gensalt()).decode() + "\x27")'
```

## 4. Set the PostgreSQL Password

Set `POSTGRES_PASSWORD` in `deployments/kubernetes/all-in-one/.env`.

**Requirements**

- Must be non-empty.
- Must not contain `@`. It splits the connection URL at the wrong place, so the host is misread.
- Must not contain `%`. It breaks the migration configuration, which runs at startup.

> **Note:**
> `deployments/kubernetes/all-in-one/config/docling-pipelines-config.yaml` does not expand `${POSTGRES_PASSWORD}`, because environment resolution is temporarily unavailable for the config file.
> It also hardcodes `database: docpipe` and `user: docpipe`, so keep `POSTGRES_DB` and `POSTGRES_USER` set to `docpipe` unless you update those fields in the config file as well.
>
> > **Workaround:** set `job_management.storage.config.password` in the config file to the `POSTGRES_PASSWORD` value from `deployments/kubernetes/all-in-one/.env`, wrapped in double quotes.

## 5. Set the OpenSearch Password

Set `OPENSEARCH_PASSWORD` in `deployments/kubernetes/all-in-one/.env`.

**Requirements**

- At least 8 characters.
- At least one upper-case letter.
- At least one lower-case letter.
- At least one digit.
- At least one special character.

---

# All-in-One Kubernetes Setup

Run all commands from the repository root.

## 1. Setup Environment

Create and fill `deployments/kubernetes/all-in-one/.env` and update `deployments/kubernetes/all-in-one/config/docling-pipelines-config.yaml` as described in [Environment Setup](#environment-setup).

---

## 2. Build Images

Build the backend + UI image:
```bash
docker build -f deployments/docker/Dockerfile --build-arg BUILD_PROFILE=cpu -t docling-pipelines:latest .
```

Build the BFF sidecar image:
```bash
docker build -f deployments/docker/bff.Dockerfile -t docling-pipelines-bff:latest .
```

> **Note:** `docker build` only makes these images available to clusters sharing the local Docker daemon (such as Docker Desktop or Colima). On `kind`, `minikube`, or remote clusters, load the images into the cluster or push them to a registry before deploying to avoid `ImagePullBackOff`.

---

## 3. Create Kubernetes Secrets & ConfigMap

### Load Environment Variables
```bash
set -a
source deployments/kubernetes/all-in-one/.env
set +a
```

### Create Application Secrets
```bash
kubectl create secret generic docpipe-secrets \
  --from-literal=JWT_SECRET_KEY="$JWT_SECRET_KEY" \
  --from-literal=DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH="$DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH" \
  --from-literal=POSTGRES_DB="$POSTGRES_DB" \
  --from-literal=POSTGRES_USER="$POSTGRES_USER" \
  --from-literal=POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
  --from-literal=OPENSEARCH_PASSWORD="$OPENSEARCH_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f -
```

### Create Config ConfigMap
```bash
kubectl create configmap docpipe-config \
  --from-file=docling-pipelines-config.yaml=deployments/kubernetes/all-in-one/config/docling-pipelines-config.yaml \
  --dry-run=client -o yaml | kubectl apply -f -
```

---

## 4. Start Stack

### Deploy Backing Services
```bash
kubectl apply -R -f deployments/kubernetes/all-in-one/services/
```

### Deploy Docling Pipelines
```bash
kubectl apply -f deployments/kubernetes/all-in-one/docpipe/
```

### Wait for Deployments
```bash
kubectl rollout status deploy/postgres deploy/docling-serve deploy/ollama deploy/opensearch deploy/docpipe --timeout=300s
```

### Wait for Ollama Model Pull
```bash
kubectl wait --for=condition=complete job/ollama-init --timeout=300s
```

### Copy Sample Documents into PVC
Copy `sample_documents/` for the UI sample pipeline (persisted on `docpipe-data`):
```bash
tar -cf - -C sample_documents . | kubectl exec -i deploy/docpipe -c docpipe -- python -c "import sys, tarfile; tarfile.open(fileobj=sys.stdin.buffer, mode='r|').extractall('/opt/app-root/src/sample_documents', filter='data')"
```

Copy sample invoices for the API sample flow (persisted on `docpipe-data`):
```bash
tar -cf - -C tests/fixtures/invoices . | kubectl exec -i deploy/docpipe -c docpipe -- python -c "import sys, tarfile; tarfile.open(fileobj=sys.stdin.buffer, mode='r|').extractall('/documents', filter='data')"
```

### Verify Pods
```bash
kubectl get pods
```

### Forward Service Port
Run in a separate terminal to expose `docpipe` on `localhost:8080`:
```bash
kubectl port-forward svc/docpipe 8080:8080
```

### Verify Backend Health
```bash
curl -fs http://localhost:8080/health
```

---

## 5. Run the Sample Flow with the API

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

Uses the full Docker/Kubernetes flow (`sample_flows/quickstart/docker_full_flow_with_docling_serve.json`):
`ingest_source` -> `extract_operator` -> `chunker` -> `embeddings` -> `vectordb`.

```bash
FLOW_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/flows \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_full_flow_with_docling_serve.json \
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
Repeat until `job_stats.status` is `Completed`. `Failed`, `Canceled` and `Aborted` are final failures:
```bash
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
```

### Verify OpenSearch Documents
```bash
kubectl exec deploy/opensearch -- sh -c \
  'curl --fail-with-body -sS -u "admin:$OPENSEARCH_INITIAL_ADMIN_PASSWORD" http://localhost:9200/docker-full-flow-with-docling-serve/_count'
```

---

## 6. Run the Sample Flow from the UI

### Open the UI

With `kubectl port-forward svc/docpipe 8080:8080` running, browse to `http://localhost:8080/ui` and log in as `admin` with the password you hashed in Step 1.

### Create & Run the Sample Flow

1. On **Home**, click **Start** on the **Get started with sample data** tile.
2. The canvas opens with the pre-built pipeline in project `Default_Docling_Pipeline_Project`, in a flow named `Sample_Ingestion_Flow_<timestamp>`.
3. Click **Run flow** in the canvas toolbar.
4. The flow run page opens and the run completes with all nodes green.

### Verify OpenSearch Documents
```bash
kubectl exec deploy/opensearch -- sh -c \
  'curl --fail-with-body -sS -u "admin:$OPENSEARCH_INITIAL_ADMIN_PASSWORD" "http://localhost:9200/sample_flow_index*/_count"'
```

---

## 7. Stop Stack

Stop any active `kubectl port-forward` session (`Ctrl+C` in its terminal).

### Stop Workloads (Keep Persistent Volumes & Secrets)
```bash
kubectl delete deploy,svc,job -l 'app in (docpipe,postgres,docling-serve,ollama,opensearch)' --ignore-not-found
```

### Delete Persistent Volumes, Secrets, and ConfigMap
```bash
kubectl delete -f deployments/kubernetes/all-in-one/docpipe/ --ignore-not-found
kubectl delete -R -f deployments/kubernetes/all-in-one/services/ --ignore-not-found
kubectl delete secret docpipe-secrets --ignore-not-found
kubectl delete configmap docpipe-config --ignore-not-found
```

### Verify Cleanup
```bash
kubectl get all,pvc,secret,configmap
```
