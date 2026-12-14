# Spec Delta

## ADDED Requirements

### Requirement: Slack topic provisioning and schema registration
The event-streaming Compose deployment SHALL always create the ingest dead-letter topic `${KAFKA_INPUT_TOPIC}.dlq` with fourteen-day retention. With the Slack profile enabled it SHALL also create `slack.raw`, `slack.questions`, and `slack.questions.dlq`, and register the question-event schema before any Slack service starts.

#### Scenario: Slack topics created on startup
- **WHEN** the Compose stack is started with the Slack profile enabled
- **THEN** `kafka-init` creates `slack.raw`, `slack.questions`, and `slack.questions.dlq` with their default retention, together with the input topic and `${KAFKA_INPUT_TOPIC}.dlq`

#### Scenario: Question schema registered before consumers start
- **WHEN** the stack starts
- **THEN** the question-event schema is registered before the router or answerer begins producing or consuming

#### Scenario: Slack profile disabled
- **WHEN** the stack starts without the Slack profile or env file
- **THEN** the existing input topic (`docpipe-input` unless overridden), its schema, and `${KAFKA_INPUT_TOPIC}.dlq` are created and no `slack.*` topic is provisioned

### Requirement: Slack profile env file
The Slack profile SHALL ship an env file that sets `KAFKA_INPUT_TOPIC` to `docpipe.input` and `DOCPIPE_EVENT_FORBIDDEN_VALUE_PREFIXES` to `xapp-`. The existing `.env.example` default for `KAFKA_INPUT_TOPIC` SHALL NOT change.

#### Scenario: Slack env file used
- **WHEN** the stack starts with the Slack env file
- **THEN** the input topic is `docpipe.input` and its schema subject is `docpipe.input-value`

#### Scenario: Default env file unchanged
- **WHEN** the stack starts with `.env.example`
- **THEN** the input topic is still `docpipe-input`
