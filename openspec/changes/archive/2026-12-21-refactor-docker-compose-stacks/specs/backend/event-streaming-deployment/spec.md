## RENAMED Requirements

- FROM: `### Requirement: Slim Backend Deployment & Support Services`
- TO: `### Requirement: Backend Deployment & Support Services`

## MODIFIED Requirements

### Requirement: Event Streaming Topology and Schema Registration
The deployment SHALL provide an Apache Kafka broker in KRaft mode, automatic input topic creation via `kafka-init`, and Confluent Schema Registry with automatic event schema registration on startup.

#### Scenario: Automatic topic and schema initialization
- **WHEN** the event-streaming compose stack is launched
- **THEN** `kafka` starts in KRaft mode, `kafka-init` creates the input topic, `schema-registry` boots after Kafka is healthy, and `schema-registry-init` registers the JSON event schema before `docpipe` starts consuming.

### Requirement: Explicit Dependency Ordering and Verified Health Checks
The deployment SHALL check readiness for Ollama, OpenSearch, Kafka, and Schema Registry. Docpipe SHALL wait for those services to be healthy and for schema registration and Ollama initialization to complete successfully.

#### Scenario: Service startup order
- **WHEN** the event-streaming Compose stack starts
- **THEN** `docpipe` waits for `ollama`, `opensearch`, `kafka`, and `schema-registry` to be healthy and for `schema-registry-init` and `ollama-init` to complete successfully before starting the API and event listener.

### Requirement: Backend Deployment & Support Services
The stack SHALL build the Docpipe API using the default `cpu` profile (`--extra event-streaming`) and provide containerized services (`ollama`, `opensearch`, `opensearch-dashboards`) sufficient to execute complete streaming pipelines with in-container `docling_library` extraction.

#### Scenario: End-to-end event execution
- **WHEN** an event is published to the input Kafka topic matching an active event mapping
- **THEN** Docpipe dispatches the event, runs extraction in-container via `docling_library`, generates embeddings via Ollama, and indexes the resulting chunks into OpenSearch.
