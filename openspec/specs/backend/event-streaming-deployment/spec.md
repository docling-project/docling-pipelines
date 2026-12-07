# backend/event-streaming-deployment Specification

## Purpose
Provides a self-contained, one-click Docker Compose deployment for event-driven document processing in Docling Pipelines. The deployment pairs a slim Docpipe API backend with Apache Kafka (KRaft mode), Confluent Schema Registry, Docling Serve, Ollama, and OpenSearch, with pre-configured health checks and explicit dependency ordering.

## Requirements

### Requirement: Event Streaming Topology and Schema Registration
The deployment SHALL provide an Apache Kafka broker in KRaft mode, automatic input topic creation via `kafka-init`, and Confluent Schema Registry with automatic event schema registration on startup.

#### Scenario: Automatic topic and schema initialization
- **WHEN** the event-streaming compose stack is launched
- **THEN** `kafka` starts in KRaft mode, `kafka-init` creates the input topic, `schema-registry` boots after Kafka is healthy, and `register-schema` registers the JSON event schema before `docpipe` starts consuming.

### Requirement: Explicit Dependency Ordering and Verified Health Checks
The deployment SHALL check readiness for Docling Serve, Ollama, OpenSearch, Kafka, and Schema Registry. Docpipe SHALL wait for those services to be healthy and for schema registration to complete successfully.

#### Scenario: Service startup order
- **WHEN** the event-streaming Compose stack starts
- **THEN** `docpipe` waits for `docling-serve`, `ollama`, `opensearch`, `kafka`, and `schema-registry` to be healthy and for `register-schema` to complete successfully before starting the API and event listener.

### Requirement: Slim Backend Deployment & Support Services
The stack SHALL build the Docpipe API using the slim profile (`--extra event-streaming`) and provide containerized services (`docling-serve`, `ollama`, `opensearch`) sufficient to execute complete streaming pipelines without local Python ML or docling module dependencies.

#### Scenario: End-to-end event execution
- **WHEN** an event is published to the input Kafka topic matching an active event mapping
- **THEN** Docpipe dispatches the event, calls `docling-serve` for extraction, generates embeddings via Ollama, and indexes the resulting chunks into OpenSearch.

### Requirement: Out-of-the-Box Local Execution
The sample deployment SHALL disable Docpipe authentication, enable event streaming, and bind exposed ports to `127.0.0.1`. OpenSearch SHALL require the admin password set by `OPENSEARCH_PASSWORD`.

#### Scenario: Zero-configuration local testing
- **WHEN** a user starts the stack with the settings from `.env.example`
- **THEN** the Docpipe API and Kafka broker accept local requests without credentials, and requests to OpenSearch require the configured admin credentials.
