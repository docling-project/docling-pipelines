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
All services in the stack SHALL define health checks with start periods and retry intervals, and `docpipe` SHALL explicitly depend on every upstream service being healthy or completed.

#### Scenario: Service startup order
- **WHEN** `docker compose up -d` is executed
- **THEN** `docpipe` waits for `docling-serve`, `ollama`, `opensearch`, `kafka`, and `schema-registry` to be healthy, and `register-schema` to complete successfully before starting the API and event listener.

### Requirement: Slim Backend Deployment & Support Services
The stack SHALL build the Docpipe API using the slim profile (`--extra event-streaming`) and provide containerized services (`docling-serve`, `ollama`, `opensearch`) sufficient to execute complete streaming pipelines without local Python ML or docling module dependencies.

#### Scenario: End-to-end event execution
- **WHEN** an event is published to the input Kafka topic matching an active event mapping
- **THEN** Docpipe dispatches the event, calls `docling-serve` for extraction, generates embeddings via Ollama, and indexes the resulting chunks into OpenSearch.

### Requirement: Out-of-the-Box Local Execution
The deployment SHALL disable authentication by default (`DOCPIPE_AUTH_ENABLED: "false"`), enable event streaming (`DOCPIPE_EVENT_STREAMING_ENABLED: "true"`), and bind exposed ports to `127.0.0.1`.

#### Scenario: Zero-configuration local testing
- **WHEN** a user starts the stack using the provided `.env.example`
- **THEN** all HTTP and Kafka endpoints accept requests locally without authentication or credential setup.
