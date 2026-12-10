# backend/all-in-one-deployment Specification

## Purpose

Provides a single Docker Compose deployment that runs the Docpipe backend, BFF, PostgreSQL, Docling Serve, Ollama, and OpenSearch together.

## Requirements

### Requirement: Single-Stack Deployment

The stack SHALL run from `docker/all-in-one-deployment/` and provide the Docpipe backend, the BFF, PostgreSQL, Docling Serve, Ollama, and OpenSearch in one Docker Compose file. Each external Compose service image SHALL use an explicit version tag.

#### Scenario: End-to-end sample flow execution

- **WHEN** a user starts the documented stack, pulls the embedding model, logs in, uploads `sample_flows/quickstart/docker_full_flow.json`, and triggers a job run
- **THEN** Docpipe reads the mounted invoice files, extracts text with Docling Serve, chunks the text, generates embeddings with Ollama, and indexes the chunks in OpenSearch.

### Requirement: Explicit Dependency Ordering and Health Checks

The deployment SHALL define health checks for all services and use health-based dependencies in Compose.

#### Scenario: Service startup order

- **WHEN** the all-in-one Compose stack starts
- **THEN** the Docpipe backend waits for the BFF, PostgreSQL, Docling Serve, Ollama, and OpenSearch to become healthy before starting.

### Requirement: PostgreSQL Persistence

The stack SHALL use PostgreSQL for job management, incremental metadata, and the flow, document set, and document library repositories, and SHALL persist its data in a named volume.

#### Scenario: Data survives a stack restart

- **WHEN** a user stops and restarts the stack without removing volumes
- **THEN** existing flows and job runs remain available.

#### Scenario: PostgreSQL password in the config file

- **WHEN** the config file does not substitute environment variables
- **THEN** the documented setup instructs the user to set the PostgreSQL password in `config/docling-pipelines-config.yaml` to the value of `POSTGRES_PASSWORD`.

### Requirement: Local Access and Required Configuration

The stack SHALL bind published ports to `127.0.0.1`, keep PostgreSQL on the Compose network, and keep Docpipe authentication enabled. Compose SHALL fail to start when `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_PASSWORD`, or `OPENSEARCH_PASSWORD` is not set.

#### Scenario: Missing required variable

- **WHEN** a user runs `docker compose up` without one of the required variables set
- **THEN** Compose fails with a message naming the missing variable.

#### Scenario: Authenticated access

- **WHEN** a user starts the stack with the required variables set
- **THEN** the Docpipe API is reachable only on `127.0.0.1:8080` and requires a token from `/auth/login` for the sample flow requests.
