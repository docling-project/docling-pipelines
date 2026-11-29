# Event Streaming Setup for Docling Pipelines

Event-driven document processing with Apache Kafka, Schema Registry, and Docling Pipelines backend.

Run all commands from repository root.

---

## 1. Setup & Start Stack

```bash
cp -n docker/event-streaming/.env.example docker/event-streaming/.env
docker compose --env-file docker/event-streaming/.env -f docker/event-streaming/docker-compose.yml up --build -d
```

Verify backend health:
```bash
curl -fs http://localhost:8080/health
```

---

## 2. Pull Embedding Model

Pull required embeddings model in Ollama container:
```bash
docker compose --env-file docker/event-streaming/.env -f docker/event-streaming/docker-compose.yml \
  exec ollama ollama pull nomic-embed-text
```

---

## 3. Upload Flow Definition

Upload the sample document processing flow (`sample_flows/quickstart/docker_full_flow.json`):
```bash
FLOW_ID=$(curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/flows \
  -H 'Content-Type: application/json' \
  --data-binary @sample_flows/quickstart/docker_full_flow.json \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["flow_id"])')
echo "FLOW_ID=$FLOW_ID"
```

---

## 4. Create Event Mapping

Bind the incoming Kafka routing key (`invoices-created`) to the uploaded flow:
```bash
curl --fail-with-body -sS -X POST http://localhost:8080/api/v1/event_mappings \
  -H 'Content-Type: application/json' \
  -d "{\"key\":\"invoices-created\",\"flow_id\":\"$FLOW_ID\"}"
```

Verify the mapping:
```bash
curl --fail-with-body -sS http://localhost:8080/api/v1/event_mappings/invoices-created
```

---

## 5. Publish Event & Trigger Processing

Publish a sample document creation event using the producer helper:
```bash
EVENT_ID=$(python3 -c 'from uuid import uuid4; print(uuid4())')
EVENT_TIMESTAMP=$(python3 -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat())')

uv run --with "confluent-kafka[schemaregistry]==2.16.2" --env-file docker/event-streaming/.env \
  python docker/event-streaming/helpers/kafka_producer.py \
  --message "{\"event_id\":\"$EVENT_ID\",\"event_timestamp\":\"$EVENT_TIMESTAMP\",\"routing_key\":\"invoices-created\",\"operation\":\"create\",\"file_reference\":\"/documents/TR-INV_001_3_2.1.pdf\"}"
```

---

## 6. Verify Job & Indexed Document

Check API logs to identify the submitted job run:
```bash
docker compose --env-file docker/event-streaming/.env -f docker/event-streaming/docker-compose.yml \
  logs --tail=100 docpipe | grep "Event job run submitted"
```

Set the `JOB_RUN_ID` from the log and check status (repeat until status is `Completed`):
```bash
JOB_RUN_ID="<job_run_id from log>"
curl --fail-with-body -sS "http://localhost:8080/api/v1/job_runs/$JOB_RUN_ID" | python3 -m json.tool
```

Verify the indexed document in OpenSearch:
```bash
curl --fail-with-body -sS -u admin:MyStrongPass@123 -X POST http://localhost:9200/docker-e2e-documents/_refresh
curl --fail-with-body -sS -u admin:MyStrongPass@123 http://localhost:9200/docker-e2e-documents/_count
```

---

## 7. Optional: Listen for Events with Kafka Consumer

In a separate terminal, run the consumer helper to print events as they arrive:
```bash
KAFKA_GROUP_ID=docpipe-sample-consumer uv run --with "confluent-kafka[schemaregistry]==2.16.2" \
  --env-file docker/event-streaming/.env \
  python docker/event-streaming/helpers/kafka_consumer.py
```

---

## 8. Stop Stack

```bash
docker compose --env-file docker/event-streaming/.env -f docker/event-streaming/docker-compose.yml down
```

Add `-v` to delete persistent data volumes:
```bash
docker compose --env-file docker/event-streaming/.env -f docker/event-streaming/docker-compose.yml down -v
```
