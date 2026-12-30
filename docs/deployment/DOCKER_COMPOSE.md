# Run Docling Pipelines with Docker Compose

Docling Pipelines provides ready-to-run Docker Compose stacks under `deployments/docker/`, each with its own setup guide:

| Deployment | Purpose | Guide |
|---|---|---|
| **All-in-One & Distributed** | Full stack with API, web UI, BFF, Postgres, Docling Serve, Ollama, OpenSearch, and optional Prefect workers | [All-in-One Setup Guide](../../deployments/docker/all-in-one-deployment/README.md) |
| **Event Streaming** | Event-driven processing with Apache Kafka and Schema Registry | [Event Streaming Setup Guide](../../deployments/docker/event-streaming/README.md) |
| **OpenLineage** | Flow, operator, and dataset lineage tracking in Marquez | [OpenLineage Setup Guide](../../deployments/docker/openlineage/README.md) |
| **OpenTelemetry** | Traces, metrics, and dashboards with Jaeger, Prometheus, and Grafana | [OpenTelemetry Setup Guide](../../deployments/docker/opentelemetry/README.md) |

## Build Profiles

[deployments/docker/Dockerfile](../../deployments/docker/Dockerfile) supports three `BUILD_PROFILE` options (plus optional `EXTRAS`):

- `cpu` *(default)* — Full local CPU dependencies.
- `gpu` — Full CUDA/GPU dependencies (`--build-arg BUILD_PROFILE=gpu`).
- `slim` — Lightweight runtime without local Docling/PyTorch models, for pipelines that delegate extraction and chunking to Docling Serve (`--build-arg BUILD_PROFILE=slim`).

See each deployment's README above for prerequisites, environment setup, startup, and teardown commands.
