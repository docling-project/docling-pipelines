# Spec Delta

## Purpose

Defines the Kafka-level contract shared by the Slack bridge, router, docpipe ingest worker, answerer, and dead-letter
replay consumer: topics, record keys and headers, event identity, schemas, retention, question dead-letter handling,
per-service access, and the Slack Compose profile.

## ADDED Requirements

### Requirement: Slack topic inventory and ownership
The system SHALL use exactly these topics for Slack processing: `slack.raw`, the ingest input topic named by `KAFKA_INPUT_TOPIC` (`docpipe.input` in the Slack profile), its dead-letter topic `${KAFKA_INPUT_TOPIC}.dlq`, `slack.questions`, and `slack.questions.dlq`. Each topic SHALL have one producing service and one consuming service as stated in the scenarios below. Every component SHALL take the input topic name from `KAFKA_INPUT_TOPIC` and SHALL NOT hard-code it.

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

### Requirement: Ingest routing keys
A Slack event on the input topic SHALL use one of two routing keys. A `create` or `update` event SHALL use `slack.ingest`, which selects the ingest flow `slack_rag_kafka_milvus.json`. A `delete` event SHALL use `slack.delete`, which selects the one-node delete flow `slack_delete_milvus.json`. No Slack event SHALL use any other routing key.

#### Scenario: New message
- **WHEN** the router emits an event for a new message
- **THEN** its operation is `create` and its routing key is `slack.ingest`

#### Scenario: Deleted message
- **WHEN** the router emits an event for a deleted message
- **THEN** its operation is `delete` and its routing key is `slack.delete`

#### Scenario: Edited message
- **WHEN** the router emits events for an edit that changes text or attached files
- **THEN** the first is a `delete` with routing key `slack.delete` and the second is an `update` with routing key `slack.ingest`

### Requirement: Edit events share one partition key
The `delete` event and the `update` event emitted for one edit SHALL both be keyed `<team_id>:<channel_id>:<message_ts>` on the input topic, so Kafka orders them on one partition. The router SHALL produce the `delete` before the `update`. The raw `slack.raw` records of one thread already share one partition by the raw key, so the router reads an edit's raw record in order relative to the message it edits.

#### Scenario: Delete precedes update
- **WHEN** the router emits the pair for one edit
- **THEN** both records carry the same key, land on the same partition of the input topic, and the `delete` has the lower offset

#### Scenario: Ordering from the raw topic
- **WHEN** a message and its later edit are on `slack.raw`
- **THEN** both records share the raw key for the thread and the edit is read after the original message

### Requirement: Deterministic ingest event identity
A Slack ingest event on the input topic SHALL use an `event_id` that is a UUIDv5 over the name `{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}` in the namespace `3108deb7-345b-54f6-a26e-75a86c3a533d`, which is itself the UUIDv5 of the URL `urn:docpipe:slack-ingest-event:v1` in the URL namespace. `edit_ts` SHALL be the empty string when the message has not been edited. Repeated raw events yield the same `event_id`.

#### Scenario: Duplicate raw events
- **WHEN** two raw records describe the same message state and operation
- **THEN** the router derives the same `event_id` for both

#### Scenario: Edited message
- **WHEN** a message is edited
- **THEN** the derived `event_id` differs from the one for the original message and for any earlier edit, and the `delete` and `update` events of that edit have different identifiers

#### Scenario: Events of one edit
- **WHEN** the router derives the `delete` and the `update` for one edit
- **THEN** their `event_id` values differ because the operation is part of the name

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
Every question record SHALL carry `channel_type` with one of the values `channel`, `group`, `im`, or `mpim`. The answerer SHALL accept only `channel` and `group` and SHALL treat any other or empty value as ineligible.

#### Scenario: Direct message question
- **WHEN** a question record has `channel_type` `im` or `mpim`
- **THEN** the answerer does not answer it

#### Scenario: Unknown channel type
- **WHEN** a question record has an empty or unrecognized `channel_type`
- **THEN** the answerer does not answer it

### Requirement: Channel type derivation
The router SHALL use the `channel_type` of the source envelope when it has one. Otherwise, as for `app_mention` events, a `D` channel prefix gives `im` and a `C` prefix gives `channel`, both without a lookup. For a `G` or any other prefix the router SHALL call `conversations.info`, map the result to one of the four values, and cache it for a bounded time. When the lookup fails, the router SHALL NOT emit a question and SHALL handle the record as a failed delivery.

#### Scenario: Mention without a channel type
- **WHEN** an `app_mention` event for a `C` channel lacks `channel_type`
- **THEN** the router sets `channel_type` to `channel` without a Slack call before emitting the question

#### Scenario: Private channel with a C identifier
- **WHEN** a private channel has a `C` identifier and the question is derived from the prefix as `channel`
- **THEN** the answerer still answers it, because it accepts both `channel` and `group`

#### Scenario: Group identifier needs a lookup
- **WHEN** an `app_mention` event names a `G` channel
- **THEN** the router calls `conversations.info`, maps a multi-person direct message to `mpim` and a private channel to `group`, and a second event for the same channel within the cache lifetime makes no new call

#### Scenario: Lookup fails
- **WHEN** the lookup for a `G` or unknown channel fails
- **THEN** no question is emitted for that record its raw offset is not committed, and the record is processed again instead of being answered or dropped

### Requirement: Question dead-letter records
A record on `slack.questions.dlq` SHALL be published by the answerer's own code, not by docpipe helpers. It SHALL carry the original value bytes unchanged under the original key, the headers `x-source-topic`, `x-source-partition`, `x-source-offset`, `x-failed-at`, `x-error-class`, and `x-error-message`, and a sanitized error. The answerer's producer SHALL use no value serializer, and no schema SHALL be registered for the topic.

#### Scenario: Failed question is dead-lettered
- **WHEN** the answerer fails a question record
- **THEN** the dead-letter record keeps the original key and value bytes and carries the source coordinates and a sanitized error in the named headers

#### Scenario: Undecodable question is dead-lettered
- **WHEN** a question record that cannot be deserialized is dead-lettered
- **THEN** the dead-letter value equals the original value byte for byte and the publication does not contact Schema Registry

### Requirement: Default retention
The deployment SHALL default `slack.raw`, the ingest input topic, and `slack.questions` to seven days of retention and both dead-letter topics to fourteen days. Retention SHALL be configurable per environment. Log compaction SHALL NOT be enabled on `slack.raw`.

#### Scenario: Default topic settings
- **WHEN** topics are created with no overrides
- **THEN** the three working topics retain records for seven days and the two dead-letter topics for fourteen days

#### Scenario: Compaction on the raw topic
- **WHEN** an operator configures `slack.raw`
- **THEN** the deployment does not enable compaction because the record key is not unique per message

### Requirement: Least-privilege service access
On a cluster with authorization enabled, each service principal SHALL have only the access its role needs: the bridge writes `slack.raw`; the router reads `slack.raw` and writes the input topic and `slack.questions`; the ingest worker reads the input topic and writes its dead-letter topic; the answerer reads `slack.questions` and writes `slack.questions.dlq`; the replay consumer reads the ingest dead-letter topic and the input topic and writes the input topic.

#### Scenario: Service attempts an out-of-role operation
- **WHEN** a service principal produces to or consumes from a topic outside its role on an authorization-enabled cluster
- **THEN** the broker denies the operation

#### Scenario: Replay consumer access
- **WHEN** the replay consumer principal reads the ingest dead-letter topic and the input topic
- **THEN** the broker allows both reads and denies reads of `slack.raw`

### Requirement: Access-control definition file
The change SHALL ship an access-control definition file under `services/slack/` and documentation for applying it. The file SHALL be documented as not enforced by the local Compose broker.

#### Scenario: Local stack without authorization
- **WHEN** the local Compose stack runs without broker authorization
- **THEN** the access-control file is documented as not enforced locally and is not required to start the stack

### Requirement: Slack app-level token isolation
Only the bridge SHALL be configured with the Slack app-level (`xapp-`) token. No other service, topic record, or log line SHALL contain it. The router and answerer SHALL refuse to start when their configuration contains a value with the `xapp-` prefix. The Slack Compose file SHALL give the ingest worker an explicit environment list and run a pre-exec check that exits when any environment value starts with `xapp-`, without printing the value. Core docpipe SHALL NOT gain a setting for this.

#### Scenario: Token scope
- **WHEN** the router, ingest worker, and answerer are configured
- **THEN** none of them receives the app-level token

#### Scenario: Ingest worker pre-exec check
- **WHEN** the Slack Compose file starts the ingest worker with an `xapp-` value in its environment
- **THEN** the container exits before the worker starts and the error does not echo the value

#### Scenario: App-level token supplied to the router or answerer
- **WHEN** the router or answerer starts with an `xapp-` token in its configuration
- **THEN** it exits at startup with an error that does not echo the token value

### Requirement: Slack topic provisioning and schema registration
The Slack Compose profile under `services/slack/`, layered over `deployments/docker/event-streaming/`, SHALL create `slack.raw`, `slack.questions`, and `slack.questions.dlq` with their default retention and SHALL register the question-event schema before any Slack service starts. The core stack SHALL provision the input topic and its dead-letter topic and SHALL create no `slack.*` topic.

#### Scenario: Slack topics created on startup
- **WHEN** the core stack is started with the Slack Compose file layered on it
- **THEN** the three `slack.*` topics exist with their default retention, together with the input topic and `${KAFKA_INPUT_TOPIC}.dlq`

#### Scenario: Question schema registered before consumers start
- **WHEN** the layered stack starts
- **THEN** the question-event schema is registered before the router or answerer begins producing or consuming

#### Scenario: Core stack alone
- **WHEN** the core stack starts without the Slack Compose file
- **THEN** only the input topic, its schema, and the dead-letter topic are created and no `slack.*` topic is provisioned

### Requirement: Slack env file
The Slack profile SHALL ship `services/slack/.env.slack.example`, which sets `KAFKA_INPUT_TOPIC` to `docpipe.input`. The existing `.env.example` default for `KAFKA_INPUT_TOPIC` SHALL NOT change.

#### Scenario: Slack env file used
- **WHEN** the stack starts with the Slack env file
- **THEN** the input topic is `docpipe.input` and its schema subject is `docpipe.input-value`

#### Scenario: Default env file unchanged
- **WHEN** the stack starts with `.env.example`
- **THEN** the input topic is still `docpipe-input`
