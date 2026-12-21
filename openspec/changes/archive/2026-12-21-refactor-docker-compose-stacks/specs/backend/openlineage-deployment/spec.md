## RENAMED Requirements

- FROM: `### Requirement: Slim Backend Deployment and Support Services`
- TO: `### Requirement: Backend Deployment and Support Services`

## MODIFIED Requirements

### Requirement: Backend Deployment and Support Services

The stack SHALL run from `deployments/docker/openlineage/` and build the Docpipe API using the default `cpu` profile with `--extra lineage`. It SHALL provide Ollama, OpenSearch, and OpenSearch Dashboards. Each external Compose service image SHALL use an explicit version tag.

#### Scenario: End-to-end sample flow execution

- **WHEN** a user starts the documented stack, uploads `sample_flows/quickstart/docker_full_flow.json`, and triggers a job run
- **THEN** Docpipe reads the mounted invoice files, extracts text in-container with `docling_library`, chunks the text, generates embeddings with Ollama, and indexes the chunks in OpenSearch.

### Requirement: Explicit Dependency Ordering and Health Checks

The deployment SHALL define health checks for all services and use health-based dependencies in Compose.

#### Scenario: Service startup order

- **WHEN** the OpenLineage Compose stack starts
- **THEN** Marquez waits for PostgreSQL, the Marquez web UI waits for the Marquez API, and Docpipe waits for Ollama initialization (`ollama-init`), OpenSearch, and the Marquez API to become healthy or complete.
