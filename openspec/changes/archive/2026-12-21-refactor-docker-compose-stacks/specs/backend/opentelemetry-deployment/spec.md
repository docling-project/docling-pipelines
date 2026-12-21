## RENAMED Requirements

- FROM: `### Requirement: Slim Backend Deployment & Support Services`
- TO: `### Requirement: Backend Deployment & Support Services`

## MODIFIED Requirements

### Requirement: Backend Deployment & Support Services
The stack SHALL build the Docpipe API using the default `cpu` profile (`--extra telemetry`) and provide containerized services (`ollama`, `opensearch`, `opensearch-dashboards`) sufficient to execute complete pipelines with in-container `docling_library` extraction.

#### Scenario: Full pipeline execution and instrumentation
- **WHEN** an end-to-end pipeline is executed
- **THEN** Docpipe uses `docling_library` for in-container parsing, Ollama for embeddings, and OpenSearch for vector indexing, emitting spans and `operator_execution_duration_milliseconds_count` metrics.
