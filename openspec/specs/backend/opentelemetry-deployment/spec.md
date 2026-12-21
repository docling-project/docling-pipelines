# backend/opentelemetry-deployment Specification

## Purpose
Provides a self-contained, one-click Docker Compose deployment for OpenTelemetry observability in Docling Pipelines. The deployment pairs a slim Docpipe API backend with an integrated telemetry tri-stack (Jaeger, Prometheus, Grafana), pre-configures signal routing, and replaces legacy unmaintained telemetry compose definitions.

## Requirements

### Requirement: Unified OTLP Telemetry Intake and Routing
The telemetry stack SHALL provide a single OTLP intake endpoint on gRPC port 4317 via Jaeger v2. Jaeger SHALL store incoming traces locally and forward received OTLP metrics over HTTP to Prometheus (`http://prometheus:9090/api/v1/otlp`).

#### Scenario: Single-endpoint telemetry export
- **WHEN** Docpipe runs with `TELEMETRY_ENABLED=true` and `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4317`
- **THEN** both trace spans and metric counters are accepted on the single intake port without requiring an intermediate collector sidecar.

#### Scenario: Metric forwarding to Prometheus
- **WHEN** Jaeger receives OTLP metrics from Docpipe
- **THEN** Jaeger forwards those metrics to Prometheus at `http://prometheus:9090/api/v1/otlp` via its configured `otlp_http/prometheus` exporter pipeline.

### Requirement: Service Compatibility and Version Pinning
The stack SHALL pin Jaeger to version `2.20.0` to preserve the `/api/services` endpoint required by Grafana's Jaeger data source plugin, and Prometheus SHALL enable `--web.enable-otlp-receiver`.

#### Scenario: Service discovery from Grafana
- **WHEN** Grafana queries service names through its Jaeger plugin
- **THEN** Jaeger responds with HTTP 200 on `/api/services` returning active services including `docling-pipelines`.

### Requirement: Pre-Provisioned Grafana Visualization
Grafana SHALL start with anonymous access enabled (`GF_AUTH_ANONYMOUS_ENABLED=true`) and provisioned data sources for Prometheus (`http://prometheus:9090`) and Jaeger (`http://jaeger:16686`).

#### Scenario: Zero-login exploration
- **WHEN** a user visits `http://localhost:3000`
- **THEN** Grafana opens without authentication prompts and provides immediate access to both Jaeger traces and Prometheus metrics in the Explore view.

### Requirement: Backend Deployment & Support Services
The stack SHALL build the Docpipe API using the default `cpu` profile (`--extra telemetry`) and provide containerized services (`ollama`, `opensearch`, `opensearch-dashboards`) sufficient to execute complete pipelines with in-container `docling_library` extraction.

#### Scenario: Full pipeline execution and instrumentation
- **WHEN** an end-to-end pipeline is executed
- **THEN** Docpipe uses `docling_library` for in-container parsing, Ollama for embeddings, and OpenSearch for vector indexing, emitting spans and `operator_execution_duration_milliseconds_count` metrics.

### Requirement: Retirement of Legacy Telemetry Compose
The legacy `deployments/docker/docker-compose.telemetry.yml` file SHALL be removed and documentation SHALL point to `deployments/docker/opentelemetry/docker-compose.yml`.

#### Scenario: Documentation consistency
- **WHEN** a user follows telemetry setup instructions
- **THEN** commands and ports reference `deployments/docker/opentelemetry/` with standardized health checks and dependencies.
