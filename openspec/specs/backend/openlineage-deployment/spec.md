# backend/openlineage-deployment Specification

## Purpose

Provides a standalone Docker Compose deployment for running a Docling Pipelines flow and inspecting flow and operator lineage in Marquez.

## Requirements

### Requirement: Backend Deployment and Support Services

The stack SHALL run from `deployments/docker/openlineage/` and build the Docpipe API using the default `cpu` profile with `--extra lineage`. It SHALL provide Ollama, OpenSearch, and OpenSearch Dashboards. Each external Compose service image SHALL use an explicit version tag.

#### Scenario: End-to-end sample flow execution

- **WHEN** a user starts the documented stack, uploads `sample_flows/quickstart/docker_full_flow.json`, and triggers a job run
- **THEN** Docpipe reads the mounted invoice files, extracts text in-container with `docling_library`, chunks the text, generates embeddings with Ollama, and indexes the chunks in OpenSearch.

### Requirement: OpenLineage Event Delivery

The stack SHALL enable OpenLineage and send run events over HTTP to `http://marquez:5000/api/v1/lineage`. The sample environment SHALL default to the `docpipe` namespace and `flow` mode, and SHALL support `operator` mode when `DOCPIPE_LINEAGE_MODE=operator` is configured.

#### Scenario: Flow events in Marquez

- **WHEN** the `docker_full_flow` sample completes with the default environment settings
- **THEN** Marquez shows the `docker-full-flow` flow job in the `docpipe` namespace with its input and output datasets and recorded schemas.

#### Scenario: Operator events in Marquez

- **WHEN** the `docker_full_flow` sample completes with `DOCPIPE_LINEAGE_MODE=operator`
- **THEN** Marquez shows the flow and its five operator jobs in the `docpipe` namespace, links operator runs to the flow run, and exposes the recorded schemas of the intermediate datasets.

### Requirement: Marquez API and Web UI Deployment

The stack SHALL run the Marquez API and web UI with matching image versions and use PostgreSQL to persist lineage metadata. The UI SHALL connect to the Marquez API and be available at `http://localhost:3030`.

#### Scenario: Lineage survives a stack restart

- **WHEN** a user stops and restarts the stack with the PostgreSQL volume retained
- **THEN** existing jobs, runs, and datasets remain available in the Marquez UI.

### Requirement: Explicit Dependency Ordering and Health Checks

The deployment SHALL define health checks for all services and use health-based dependencies in Compose.

#### Scenario: Service startup order

- **WHEN** the OpenLineage Compose stack starts
- **THEN** Marquez waits for PostgreSQL, the Marquez web UI waits for the Marquez API, and Docpipe waits for Ollama initialization (`ollama-init`), OpenSearch, and the Marquez API to become healthy or complete.

### Requirement: Local Access and Configuration

The sample deployment SHALL bind published ports to `127.0.0.1`, keep PostgreSQL on the Compose network, and disable Docpipe authentication for local testing. OpenSearch SHALL use `OPENSEARCH_PASSWORD` for the admin account, and Marquez SHALL connect to PostgreSQL using `MARQUEZ_DB_PASSWORD`.

#### Scenario: Local access with the sample environment

- **WHEN** a user starts the stack with the settings from `.env.example`
- **THEN** the Docpipe API and Marquez UI are accessible locally without signing in, OpenSearch requires the configured admin credentials, and PostgreSQL is accessible to Marquez through the Compose network.
