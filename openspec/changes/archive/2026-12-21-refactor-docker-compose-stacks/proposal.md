## Why

The Docker Compose stacks under `deployments/docker/` (`all-in-one-deployment`, `all-in-one-distributed-deployment`, `event-streaming`, `openlineage`, and `opentelemetry`) duplicated definitions for shared services (`postgres`, `docling-serve`, `ollama`, `ollama-init`, `opensearch`, `opensearch-dashboards`) and drifted on image profiles, env conventions, and sample flow names. Extracting the shared services into `deployments/docker/services/` and standardizing the four stacks requires updating the five canonical deployment specs so they accurately reflect the refactored Compose topology, build profiles, required env vars, and sample flows.

## What Changes

- Update `backend/all-in-one-deployment` to reference `docker_full_flow_with_docling_serve.json` and require `POSTGRES_DB` and `POSTGRES_USER` alongside the existing required variables.
- Update `backend/all-in-one-distributed-deployment` to require `POSTGRES_DB` and `POSTGRES_USER`, reference the `docker-full-flow-with-docling-serve` index, and replace `ollama-pull` with `ollama-init`.
- Update `backend/event-streaming-deployment` to rename `Slim Backend Deployment & Support Services` to `Backend Deployment & Support Services`, reflect the default `cpu` build profile with in-container `docling_library` extraction, include `opensearch-dashboards`, and replace `register-schema` with `schema-registry-init` and add `ollama-init` in startup ordering.
- Update `backend/openlineage-deployment` to rename `Slim Backend Deployment and Support Services` to `Backend Deployment and Support Services`, reflect the default `cpu` build profile with in-container `docling_library` extraction, include `opensearch-dashboards`, and wait for `ollama-init` instead of `docling-serve`/`ollama`.
- Update `backend/opentelemetry-deployment` to rename `Slim Backend Deployment & Support Services` to `Backend Deployment & Support Services`, reflect the default `cpu` build profile with in-container `docling_library` extraction, and include `opensearch-dashboards`.

## Capabilities

### New Capabilities
- None

### Modified Capabilities
- `backend/all-in-one-deployment`: updated sample flow name and required PostgreSQL environment variables.
- `backend/all-in-one-distributed-deployment`: updated required PostgreSQL environment variables, base sample index name, and `ollama-init` dependency name.
- `backend/event-streaming-deployment`: switched from slim + `docling-serve` to default `cpu` + `docling_library`, added `opensearch-dashboards`, and updated init service names (`schema-registry-init`, `ollama-init`).
- `backend/openlineage-deployment`: switched from slim + `docling-serve` to default `cpu` + `docling_library`, added `opensearch-dashboards`, and updated startup wait condition to `ollama-init`.
- `backend/opentelemetry-deployment`: switched from slim + `docling-serve` to default `cpu` + `docling_library` and added `opensearch-dashboards`.

## Impact

- Canonical specs updated via `openspec archive` for the five Docker deployment capabilities listed above.
- Matches the Docker Compose refactoring already implemented in PR #971 (`deployments/docker/services/` and the four stack directories).
