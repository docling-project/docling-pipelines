# Spec Delta

## ADDED Requirements

### Requirement: Dead-letter topic provisioning and schema registration
The event-streaming Compose deployment SHALL create the dead-letter topic `${DOCPIPE_EVENT_DLQ_TOPIC:-${KAFKA_INPUT_TOPIC}.dlq}` in `kafka-init` with fourteen-day retention, and `register-schema` SHALL register the `InputEvent` JSON Schema for the `-value` subject of both the input topic and the dead-letter topic before the listener starts. The helper that registers the schema SHALL accept more than one topic.

#### Scenario: Stack starts
- **WHEN** the event-streaming stack starts
- **THEN** the input topic and its dead-letter topic exist, and the event schema is registered for `<input topic>-value` and `<dead-letter topic>-value`

#### Scenario: Custom dead-letter topic
- **WHEN** `DOCPIPE_EVENT_DLQ_TOPIC` is set to a custom name
- **THEN** `kafka-init` creates that topic and `register-schema` registers the schema for its `-value` subject

#### Scenario: Schema includes the delete operation
- **WHEN** the schema is registered
- **THEN** the `operation` values are `create`, `update`, and `delete`, so a dead-lettered delete is valid under the dead-letter subject
