## MODIFIED Requirements

### Requirement: Layered Compose Overlay

The distributed deployment SHALL run from `deployments/docker/all-in-one-deployment/` by applying `docker-compose.distributed.yml` as an overlay on `docker-compose.yml` with two `-f` arguments. The overlay SHALL reuse the base services, named volumes, and the shared `.env` file, and SHALL add `prefect-server` and `prefect-worker` without redefining the shared services.

#### Scenario: Merged configuration renders

- **WHEN** `docker compose -f deployments/docker/all-in-one-deployment/docker-compose.yml -f deployments/docker/all-in-one-deployment/docker-compose.distributed.yml config` runs with `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `OPENSEARCH_PASSWORD` set
- **THEN** the command exits successfully and the resolved stack contains the base services plus `prefect-server` and `prefect-worker`

#### Scenario: Base variant stays independent

- **WHEN** a user starts only `docker-compose.yml`
- **THEN** the stack runs without Prefect, and the shared services keep the published ports and volumes defined in the base file

### Requirement: Required Configuration and Fail-Fast Interpolation

The overlay SHALL require only the variables required by the base stack, and Compose SHALL fail with a message naming any missing required variable.

#### Scenario: Missing base variables

- **WHEN** `docker compose` processes the overlay without `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, or `OPENSEARCH_PASSWORD`
- **THEN** Compose fails and the error names the missing variable

### Requirement: Sample Flow Configuration

The distributed sample flow SHALL target the `docpipe-pool` work pool with `work-pool-process` batch execution and inline batch storage, SHALL enable micro-batching, and SHALL write chunks to the `docker-distributed-full-flow` OpenSearch index.

#### Scenario: Documented distributed run

- **WHEN** an operator uploads `sample_flows/quickstart/docker_distributed_full_flow.json` and follows the documented steps
- **THEN** the run completes and `http://localhost:9200/docker-distributed-full-flow/_count` reports a non-zero count

#### Scenario: Separate index from the single-stack sample

- **WHEN** the single-stack sample and the distributed sample have both run
- **THEN** their chunks are held in the `docker-full-flow-with-docling-serve` and `docker-distributed-full-flow` indexes respectively

### Requirement: Service Health and Startup Ordering

Every distributed service SHALL define a health check, and Compose SHALL order their startup: `prefect-server` waits for `postgres`; `prefect-worker` waits for `prefect-server`, `docling-serve`, and `opensearch` to be healthy and for `ollama-init` to complete; `docpipe` waits for `prefect-server` in addition to its base dependencies.

#### Scenario: Worker waits for its dependencies

- **WHEN** the stack starts on a clean host
- **THEN** no worker starts polling before `prefect-server`, `docling-serve`, and `opensearch` are healthy and the embedding model pull has completed
