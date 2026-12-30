## MODIFIED Requirements

### Requirement: Single-Stack Deployment

The stack SHALL run from `deployments/docker/all-in-one-deployment/` and provide the Docpipe backend, the BFF, PostgreSQL, Docling Serve, Ollama, and OpenSearch in one Docker Compose file. Each external Compose service image SHALL use an explicit version tag.

#### Scenario: End-to-end sample flow execution

- **WHEN** a user starts the documented stack, logs in, uploads `sample_flows/quickstart/docker_full_flow_with_docling_serve.json`, and triggers a job run
- **THEN** Docpipe reads the mounted invoice files, extracts text with Docling Serve, chunks the text, generates embeddings with Ollama, and indexes the chunks in OpenSearch.

### Requirement: Local Access and Required Configuration

The stack SHALL bind published ports to `127.0.0.1`, keep PostgreSQL on the Compose network, and keep Docpipe authentication enabled. Compose SHALL fail to start when `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, or `OPENSEARCH_PASSWORD` is not set.

#### Scenario: Missing required variable

- **WHEN** a user runs `docker compose up` without one of the required variables set
- **THEN** Compose fails with a message naming the missing variable.

#### Scenario: Authenticated access

- **WHEN** a user starts the stack with the required variables set
- **THEN** the Docpipe API is reachable only on `127.0.0.1:8080` and requires a token from `/auth/login` for the sample flow requests.
