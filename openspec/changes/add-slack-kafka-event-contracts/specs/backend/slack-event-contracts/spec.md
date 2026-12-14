# Spec Delta

## Purpose

Defines the Kafka-level contract shared by the Slack bridge, router, docpipe ingest worker, and answerer: topics,
record keys and headers, event identity, schemas, retention, dead-letter records, and per-service access.

## ADDED Requirements

### Requirement: Slack topic inventory and ownership
The system SHALL use exactly these topics for Slack processing: `slack.raw`, the ingest input topic named by `KAFKA_INPUT_TOPIC` (default `docpipe.input`), its dead-letter topic `${KAFKA_INPUT_TOPIC}.dlq`, `slack.questions`, and `slack.questions.dlq`. Each topic SHALL have one producing service and one consuming service as stated in the scenarios below. Every component SHALL take the input topic name from `KAFKA_INPUT_TOPIC` and SHALL NOT hard-code it.

#### Scenario: Producers and consumers
- **WHEN** the topology is deployed
- **THEN** the bridge produces `slack.raw`; the router consumes it and produces the input topic and `slack.questions`; the ingest worker consumes the input topic and produces its dead-letter topic; the answerer consumes `slack.questions` and produces `slack.questions.dlq`

#### Scenario: Input topic name is configurable
- **WHEN** `KAFKA_INPUT_TOPIC` is set to a custom name
- **THEN** the router, ingest worker, topic provisioning, and schema registration all use that name and its dead-letter topic is `<name>.dlq`

### Requirement: Raw envelope record
A `slack.raw` record SHALL carry the received Slack Socket Mode envelope unmodified as its value, and the headers `envelope_id`, `team_id`, `received_at`, `retry_num`, and `retry_reason`. No classification or filtering SHALL be applied before the record is produced.

#### Scenario: Envelope is recorded unmodified
- **WHEN** the bridge receives an envelope of any type
- **THEN** the produced record value equals the received envelope and the five headers are present

#### Scenario: Redelivered envelope
- **WHEN** Slack redelivers an envelope with `retry_num` greater than zero
- **THEN** the record carries the redelivery `retry_num` and `retry_reason` and is still produced

### Requirement: Raw header defaults
The bridge SHALL populate `team_id` from the envelope's `team_id`, then from `payload.team.id`, then with the literal `unknown`. It SHALL set `retry_num` to `0` and `retry_reason` to the empty string when the envelope omits them. `received_at` SHALL be the UTC time the bridge received the envelope, in ISO-8601 form.

#### Scenario: Envelope without a team identifier
- **WHEN** an envelope has no top-level `team_id` and no `payload.team.id`
- **THEN** the `team_id` header is `unknown` and the record is still produced

#### Scenario: First delivery
- **WHEN** an envelope carries no `retry_attempt` or `retry_reason`
- **THEN** the headers `retry_num` and `retry_reason` are `0` and the empty string

### Requirement: Raw record partition key
A `slack.raw` record key SHALL be `<team_id>:<channel>:<anchor_ts>`, where the anchor timestamp depends on the envelope shape, so every event of one thread maps to one partition. Non-message envelopes SHALL use the key `<team_id>:system`, and a non-message envelope whose team cannot be determined SHALL use `unknown:system`.

#### Scenario: Message, file share, and thread broadcast
- **WHEN** the event is a normal message, `file_share`, or `thread_broadcast`
- **THEN** the anchor timestamp is `event.thread_ts` when present, otherwise `event.ts`

#### Scenario: Edited message
- **WHEN** the event is `message_changed`
- **THEN** the anchor timestamp is `event.message.thread_ts` when present, otherwise `event.message.ts`, and never `event.ts`

#### Scenario: Deleted message
- **WHEN** the event is `message_deleted`
- **THEN** the anchor timestamp is `event.previous_message.thread_ts` when present, otherwise `event.deleted_ts`

#### Scenario: Non-message envelope
- **WHEN** the envelope is not a message event
- **THEN** the key is `<team_id>:system`

#### Scenario: Non-message envelope without a team
- **WHEN** the envelope is not a message event and no team identifier is available
- **THEN** the key is `unknown:system`

### Requirement: Derived topic keys
A record on the ingest input topic and a record on `slack.questions` SHALL be keyed `<team_id>:<channel_id>:<message_ts>`. A record on either dead-letter topic SHALL keep the key of the record it replaces.

#### Scenario: Router output keys
- **WHEN** the router emits an ingest event and a question for the same message
- **THEN** both records use the key `<team_id>:<channel_id>:<message_ts>` so repeated events for one message stay ordered on one partition

#### Scenario: Dead-lettered record keeps its key
- **WHEN** a service dead-letters a record
- **THEN** the dead-letter record carries the key of the original record

### Requirement: Deterministic ingest event identity
A Slack ingest event on the input topic SHALL use `routing_key` `slack` and an `event_id` that is a UUIDv5 over the name `{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}` in the namespace `3108deb7-345b-54f6-a26e-75a86c3a533d`, which is itself the UUIDv5 of the URL `urn:docpipe:slack-ingest-event:v1` in the URL namespace. `edit_ts` SHALL be the empty string when the message has not been edited. Repeated raw events yield the same `event_id`.

#### Scenario: Duplicate raw events
- **WHEN** two raw records describe the same message state and operation
- **THEN** the router derives the same `event_id` for both

#### Scenario: Edited message
- **WHEN** a message is edited
- **THEN** the derived `event_id` differs from the one for the original message and for any earlier edit

#### Scenario: Reference identity vector
- **WHEN** the name is `T1|C1|1700000000.000100||create`
- **THEN** the derived `event_id` is `ab143469-af75-559c-a896-741ca877c519`

### Requirement: Question event schema
A `slack.questions` record SHALL conform to a versioned JSON schema registered in Schema Registry. The schema SHALL define exactly the fields `schema_version`, `team_id`, `channel_id`, `channel_type`, `user_id`, `message_ts`, `thread_ts`, and `question_text`, all required, and SHALL forbid additional properties. `thread_ts` SHALL be the parent thread timestamp, or equal `message_ts` when the message is not in a thread. A record that does not validate SHALL NOT be produced.

#### Scenario: Valid question
- **WHEN** the router emits a question for a channel message
- **THEN** the record validates against the registered schema and carries the originating `channel_id`

#### Scenario: Schema change
- **WHEN** the schema is revised
- **THEN** `schema_version` increases and consumers can distinguish old and new records

#### Scenario: Unknown field
- **WHEN** a record carries a field outside the defined set
- **THEN** the record fails schema validation and is not produced

### Requirement: Channel type is always present
Every question record SHALL carry `channel_type` with one of the values `channel`, `group`, `im`, or `mpim`. When the source envelope omits the channel type, as `app_mention` events do, the router SHALL derive it from the channel identifier prefix, or from a Slack channel lookup when the prefix is ambiguous. The answerer SHALL accept only `channel` and `group` and SHALL treat any other or empty value as ineligible.

#### Scenario: Mention without a channel type
- **WHEN** an `app_mention` event lacks `channel_type`
- **THEN** the router sets `channel_type` from the channel identifier or a lookup before emitting the question

#### Scenario: Direct message question
- **WHEN** a question record has `channel_type` `im` or `mpim`
- **THEN** the answerer does not answer it

#### Scenario: Unknown channel type
- **WHEN** a question record has an empty or unrecognized `channel_type`
- **THEN** the answerer does not answer it

### Requirement: Dead-letter record shape
A record on the ingest dead-letter topic or `slack.questions.dlq` SHALL carry the original payload unchanged under the original key, and the headers `x-source-topic`, `x-source-partition`, `x-source-offset`, `x-attempt-count`, `x-failed-at`, `x-error-class`, and `x-error-message`. The error class and message SHALL be sanitized. Headers SHALL NOT contain stack traces, file paths, URIs, or credentials.

#### Scenario: Failed record is dead-lettered
- **WHEN** a service exhausts its retries for a record
- **THEN** the dead-letter record preserves the original payload and carries the source coordinates and attempt count in the named headers

#### Scenario: Error text contains sensitive detail
- **WHEN** the underlying error message includes a path or URI
- **THEN** the dead-letter headers contain only the sanitized class and message

### Requirement: Dead-letter value is the original bytes
A dead-letter record's value SHALL be the exact bytes of the failed record's value, including any Schema Registry framing. Producers SHALL write it with no value serializer and SHALL NOT register a schema for a dead-letter topic.

#### Scenario: Undecodable value is dead-lettered
- **WHEN** a record that cannot be deserialized is dead-lettered
- **THEN** the dead-letter value equals the original value byte for byte and the publication succeeds without contacting Schema Registry

### Requirement: Default retention
The deployment SHALL default `slack.raw`, the ingest input topic, and `slack.questions` to seven days of retention and both dead-letter topics to fourteen days. Retention SHALL be configurable per environment. Log compaction SHALL NOT be enabled on `slack.raw`.

#### Scenario: Default topic settings
- **WHEN** topics are created with no overrides
- **THEN** the three working topics retain records for seven days and the two dead-letter topics for fourteen days

#### Scenario: Compaction on the raw topic
- **WHEN** an operator configures `slack.raw`
- **THEN** the deployment does not enable compaction because the record key is not unique per message

### Requirement: Least-privilege service access
On a cluster with authorization enabled, each service principal SHALL have only the access its role needs: the bridge writes `slack.raw`; the router reads `slack.raw` and writes the input topic and `slack.questions`; the ingest worker reads the input topic and writes its dead-letter topic; the answerer reads `slack.questions` and writes `slack.questions.dlq`. The change SHALL ship an access-control definition file and documentation for applying it.

#### Scenario: Service attempts an out-of-role operation
- **WHEN** a service principal produces to or consumes from a topic outside its role on an authorization-enabled cluster
- **THEN** the broker denies the operation

#### Scenario: Local stack without authorization
- **WHEN** the local Compose stack runs without broker authorization
- **THEN** the access-control file is documented as not enforced locally and is not required to start the stack

### Requirement: Slack app-level token isolation
Only the bridge SHALL be configured with the Slack app-level (`xapp-`) token. No other service, topic record, or log line SHALL contain it. The router, ingest worker, and answerer SHALL refuse to start when their configuration contains a value with the `xapp-` prefix.

#### Scenario: Token scope
- **WHEN** the router, ingest worker, and answerer are configured
- **THEN** none of them receives the app-level token

#### Scenario: App-level token supplied to a non-bridge service
- **WHEN** a non-bridge service starts with an `xapp-` token in its configuration
- **THEN** it exits at startup with an error that does not echo the token value
