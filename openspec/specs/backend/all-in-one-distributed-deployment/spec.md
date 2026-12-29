# backend/all-in-one-distributed-deployment Specification

## Purpose

Provides a distributed variant of the all-in-one Docker Compose deployment for Docling Pipelines. The variant is applied as an overlay on the single-stack compose file and adds a Prefect server and two Prefect process workers, so micro-batches of a flow run on the workers while the Docpipe API stays the submitter.

## Requirements

### Requirement: Layered Compose Overlay

The distributed deployment SHALL run from `deployments/docker/all-in-one-deployment/` by applying `docker-compose.distributed.yml` as an overlay on `docker-compose.yml` with two `-f` arguments. The overlay SHALL reuse the base services, named volumes, and the shared `.env` file, and SHALL add `prefect-server` and `prefect-worker` without redefining the shared services.

#### Scenario: Merged configuration renders

- **WHEN** `docker compose -f deployments/docker/all-in-one-deployment/docker-compose.yml -f deployments/docker/all-in-one-deployment/docker-compose.distributed.yml config` runs with `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `OPENSEARCH_PASSWORD` set
- **THEN** the command exits successfully and the resolved stack contains the base services plus `prefect-server` and `prefect-worker`

#### Scenario: Base variant stays independent

- **WHEN** a user starts only `docker-compose.yml`
- **THEN** the stack runs without Prefect, and the shared services keep the published ports and volumes defined in the base file

### Requirement: Distributed Batch Execution on Prefect Workers

The stack SHALL provide a Prefect server backed by the shared PostgreSQL instance and two process workers polling the `docpipe-pool` work pool. Workers SHALL create the work pool when it does not exist. The `docpipe` service SHALL act as the submitter, staging micro-batches and running them as child flow runs on the workers.

#### Scenario: Workers register on the pool

- **WHEN** the distributed stack is up
- **THEN** the Prefect UI at `http://127.0.0.1:4200` lists `docpipe-pool` with two workers, and each worker reports healthy through its `--with-healthcheck` endpoint

#### Scenario: Micro-batches run on the workers

- **WHEN** the distributed sample flow is submitted and triggers a job run
- **THEN** the micro-batches appear as child flow runs under **Runs** in the Prefect UI, execute on the workers, and complete without running the operator chain inside the `docpipe` API process

### Requirement: Inline Batch Storage

The stack SHALL pass micro-batches to the workers inline through Prefect parameters and SHALL NOT require an external object store. Batches carry document paths rather than document bytes, so the `prefect-worker` service SHALL mount the document and data paths at the same locations as the `docpipe` service.

#### Scenario: Workers read the same paths

- **WHEN** a worker executes a micro-batch
- **THEN** the document paths in the batch resolve on the worker to the same files as on `docpipe`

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

### Requirement: Explicit Image Pinning

Every external image in the overlay SHALL use an explicit version tag, and only the locally built `docpipe` image SHALL use the `latest` tag.

#### Scenario: No floating external tags

- **WHEN** the merged configuration is rendered
- **THEN** every external service image resolves to an explicit version tag
