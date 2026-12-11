# backend/all-in-one-distributed-deployment Specification

## Purpose

Provides a distributed variant of the all-in-one Docker Compose deployment for Docling Pipelines. The variant is applied as an overlay on the single-stack compose file and adds a Prefect server, two Prefect process workers, and SeaweedFS S3 storage, so micro-batches of a flow run on the workers while the Docpipe API stays the submitter.

## Requirements

### Requirement: Layered Compose Overlay

The distributed deployment SHALL run from `docker/all-in-one-deployment/` by applying `docker-compose.distributed.yml` as an overlay on `docker-compose.yml` with two `-f` arguments. The overlay SHALL reuse the base services, named volumes, and the shared `.env` file, and SHALL add `prefect-server`, `prefect-worker`, and `seaweedfs` without redefining the shared services.

#### Scenario: Merged configuration renders

- **WHEN** `docker compose -f docker/all-in-one-deployment/docker-compose.yml -f docker/all-in-one-deployment/docker-compose.distributed.yml config` runs with `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_PASSWORD`, `OPENSEARCH_PASSWORD`, and `SEAWEEDFS_SECRET_KEY` set
- **THEN** the command exits successfully and the resolved stack contains the base services plus `prefect-server`, `prefect-worker`, and `seaweedfs`

#### Scenario: Base variant stays independent

- **WHEN** a user starts only `docker-compose.yml`
- **THEN** the stack runs without Prefect or SeaweedFS, and the shared services keep the published ports and volumes defined in the base file

### Requirement: Distributed Batch Execution on Prefect Workers

The stack SHALL provide a Prefect server backed by the shared PostgreSQL instance and two process workers polling the `docpipe-pool` work pool. Workers SHALL create the work pool when it does not exist. The `docpipe` service SHALL act as the submitter, staging micro-batches and running them as child flow runs on the workers.

#### Scenario: Workers register on the pool

- **WHEN** the distributed stack is up
- **THEN** the Prefect UI at `http://127.0.0.1:4200` lists `docpipe-pool` with two workers, and each worker reports healthy through its `--with-healthcheck` endpoint

#### Scenario: Micro-batches run on the workers

- **WHEN** the distributed sample flow is submitted and triggers a job run
- **THEN** the micro-batches appear as child flow runs under **Runs** in the Prefect UI, execute on the workers, and complete without running the operator chain inside the `docpipe` API process

### Requirement: SeaweedFS Batch Storage

The stack SHALL stage micro-batches in the `docpipe-batches` bucket of the SeaweedFS S3 gateway at `http://seaweedfs:8333`. The bucket and its access identity SHALL be created on first start, and the staged data SHALL persist in the `seaweedfs-data` named volume.

#### Scenario: Bucket created on first start

- **WHEN** the stack starts with `SEAWEEDFS_SECRET_KEY` set
- **THEN** the `docpipe-batches` bucket exists on SeaweedFS without a manual creation step

#### Scenario: Credentials match across services

- **WHEN** a batch is staged and then read by a worker
- **THEN** `docpipe`, `prefect-worker`, and `seaweedfs` use the same `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` pair

### Requirement: Required Configuration and Fail-Fast Interpolation

The overlay SHALL require `SEAWEEDFS_SECRET_KEY` in addition to the variables required by the base stack, and Compose SHALL fail with a message naming any missing required variable.

#### Scenario: Missing distributed secret

- **WHEN** `docker compose` processes the overlay without `SEAWEEDFS_SECRET_KEY` set
- **THEN** Compose fails before starting any container and the error names `SEAWEEDFS_SECRET_KEY`

#### Scenario: Missing base variables

- **WHEN** `docker compose` processes the overlay without `JWT_SECRET_KEY`, `DOCPIPE_AUTH_BOOTSTRAP_PASSWORD_HASH`, `POSTGRES_PASSWORD`, or `OPENSEARCH_PASSWORD`
- **THEN** Compose fails and the error names the missing variable

### Requirement: Sample Flow Configuration

The distributed sample flow SHALL target the `docpipe-pool` work pool with `work-pool-process` batch execution and S3 batch storage, SHALL enable micro-batching, and SHALL write chunks to the `docker-distributed-full-flow` OpenSearch index. Because flow-definition placeholders are not expanded when a flow is stored or run, the batch storage `secret_access_key` SHALL be set to the `SEAWEEDFS_SECRET_KEY` value by the operator before the flow is run.

#### Scenario: Documented distributed run

- **WHEN** an operator sets the batch storage secret in `sample_flows/quickstart/docker_distributed_full_flow.json` to the `SEAWEEDFS_SECRET_KEY` value and follows the documented steps
- **THEN** the run completes and `http://localhost:9200/docker-distributed-full-flow/_count` reports a non-zero count

#### Scenario: Separate index from the single-stack sample

- **WHEN** the single-stack sample and the distributed sample have both run
- **THEN** their chunks are held in the `docker-full-flow` and `docker-distributed-full-flow` indexes respectively

### Requirement: Service Health and Startup Ordering

Every distributed service SHALL define a health check, and Compose SHALL order their startup: `prefect-server` waits for `postgres`; `prefect-worker` waits for `prefect-server` and `seaweedfs` to be healthy, for `docling-serve` and `opensearch` to be healthy, and for `ollama-pull` to complete; `docpipe` waits for `prefect-server` and `seaweedfs` in addition to its base dependencies.

#### Scenario: Worker waits for its dependencies

- **WHEN** the stack starts on a clean host
- **THEN** no worker starts polling before `prefect-server`, `seaweedfs`, `docling-serve`, and `opensearch` are healthy and the embedding model pull has completed

### Requirement: Explicit Image Pinning

Every external image in the overlay SHALL use an explicit version tag. `chrislusf/seaweedfs` SHALL be pinned to `4.57`, and only the locally built `docpipe` image SHALL use the `latest` tag.

#### Scenario: No floating external tags

- **WHEN** the merged configuration is rendered
- **THEN** every external service image resolves to an explicit version tag and `seaweedfs` resolves to `chrislusf/seaweedfs:4.57`
