# Spec Delta

## Purpose

Turns raw Slack envelopes into ingest events and question events. The router classifies messages, derives one
deterministic event per message state, and commits a raw offset only after its outputs are durable.

## ADDED Requirements

### Requirement: Ingest classification parity with the existing bot
The router SHALL ingest a channel message when its subtype is none, `thread_broadcast`, or `file_share`, or when it is a `message_changed` whose text or set of attached file identifiers differs from the previous message, and SHALL NOT ingest any other message. Bot-authored messages and messages carrying the canonical bot reply footer SHALL be dropped.

#### Scenario: Ordinary message
- **WHEN** a human posts a message with no subtype in a channel
- **THEN** the router emits one ingest event for it

#### Scenario: Edit without text change
- **WHEN** a `message_changed` event only updates reply counts or link previews
- **THEN** no ingest event is emitted

#### Scenario: Edit that removes a file
- **WHEN** a `message_changed` event leaves the text unchanged but removes an attached file
- **THEN** a `delete` event and then an `update` event are emitted for the message, as specified in "Edits emit a delete then an update"

#### Scenario: Bot-authored message
- **WHEN** the message is authored by the bot or contains a reply footer
- **THEN** it is dropped without any event

### Requirement: Mentions are questions, not content
A message that mentions the bot SHALL produce a question event and SHALL NOT produce an ingest event, including when the mention arrives as a `thread_broadcast` or as an edit of an earlier message. The mention check SHALL run before the edit rule. A `!sync` command SHALL produce neither. The text after the mention, or after `!ask`, SHALL be the question, and its `channel_type` SHALL be populated even for `app_mention` events that omit it.

#### Scenario: Mention in a channel
- **WHEN** a user writes `@bot what changed in the release?`
- **THEN** one question event is emitted and no ingest event

#### Scenario: Mention broadcast from a thread
- **WHEN** a thread reply that mentions the bot is also sent to the channel (`thread_broadcast`)
- **THEN** one question event is emitted and no ingest event

#### Scenario: Edited message that mentions the bot
- **WHEN** a `message_changed` event contains a message that mentions the bot
- **THEN** no ingest event is emitted for it

#### Scenario: Sync command
- **WHEN** a user writes `@bot !sync`
- **THEN** no event is emitted

#### Scenario: App mention without a channel type
- **WHEN** an `app_mention` event arrives
- **THEN** the emitted question carries `channel_type` taken from the envelope, or derived from the channel by the contract rule (prefix for `C` and `D`, cached lookup for `G` and unknown prefixes)

#### Scenario: Channel lookup fails
- **WHEN** the lookup needed for a `G` channel fails
- **THEN** no question is emitted for that record, its raw offset is not committed, and it is processed again

### Requirement: Direct messages are out of scope
The router SHALL drop messages from direct and group direct conversations, emitting neither ingest nor question events, and SHALL count and log each drop without message text.

#### Scenario: Direct message to the bot
- **WHEN** a message arrives in a conversation of type `im` or `mpim`
- **THEN** no event is emitted and the drop is counted

### Requirement: Ingest event shape
Each ingest event SHALL have a deterministic `event_id` and record key as defined by the event contract, and a message reference as `file_reference`, adding the parent timestamp hint for replies. The operation SHALL be `create` for a new message, `update` for an edit that changes text or attached files, and `delete` for a deleted message or for the removal step of an edit. The routing key SHALL be `slack.ingest` for `create` and `update` events and `slack.delete` for `delete` events.

#### Scenario: Reply
- **WHEN** a reply is posted in a thread
- **THEN** the event is `create` with routing key `slack.ingest` and the reference is the reply's message reference with its parent hint

#### Scenario: Deleted message
- **WHEN** a `message_deleted` envelope arrives
- **THEN** a `delete` event with routing key `slack.delete` references the deleted message

### Requirement: Edits emit a delete then an update
For a `message_changed` event that changes a message's text or attached file identifiers and is not a bot mention, the router SHALL emit a `delete` (routing key `slack.delete`) and then an `update` (routing key `slack.ingest`) for the same message, both with the record key `<team_id>:<channel_id>:<message_ts>`. It SHALL commit the raw offset only after both are delivered.

#### Scenario: Edit changes the text
- **WHEN** a message is edited so its text differs
- **THEN** the router emits a `slack.delete` `delete` and then a `slack.ingest` `update`, both with the same key, and the `delete` is produced first

#### Scenario: Edit removes a file
- **WHEN** an edit leaves the text unchanged and removes an attached file
- **THEN** the same pair is emitted, so the removed file's rows are purged before the message is re-ingested

#### Scenario: Edit leaves no ingestible content
- **WHEN** an edit leaves the message with no text and no files
- **THEN** the `delete` and the `update` are still emitted

#### Scenario: Second event fails to deliver
- **WHEN** the `update` cannot be delivered after the `delete` was delivered
- **THEN** the raw offset is not committed and both events are produced again on retry, which is safe because both are idempotent

### Requirement: Event mappings for both routing keys
The Slack deployment SHALL register event mappings for both routing keys before the router produces its first event: `slack.ingest` to the saved flow created from `slack_rag_kafka_milvus.json` and `slack.delete` to the saved flow created from `slack_delete_milvus.json`. Registration SHALL be repeatable without creating duplicate mappings or flows.

#### Scenario: Fresh stack
- **WHEN** the Slack Compose profile starts on an empty stack
- **THEN** both mappings exist and resolve to their flows before the router starts producing

#### Scenario: Registration run twice
- **WHEN** the registration step runs a second time
- **THEN** each routing key still has exactly one mapping and no flow is duplicated

#### Scenario: Delete event dispatched
- **WHEN** the ingest worker consumes an event with routing key `slack.delete`
- **THEN** it resolves the one-node delete flow and does not run the ingest flow

### Requirement: At most one question per message
However many raw events describe one mention (for example a message event and an app mention), the router SHALL emit one question event per team, channel, and message timestamp. Duplicates the router cannot detect SHALL still carry the same question identity so the answerer collapses them.

#### Scenario: Message plus app mention
- **WHEN** both a `message` and an `app_mention` event arrive for one timestamp
- **THEN** exactly one question event is produced

#### Scenario: Router restart replays the record
- **WHEN** the same raw record is processed again after a restart
- **THEN** the question event carries the same identity as before

### Requirement: Commit raw offsets after outputs are durable
The router SHALL commit a `slack.raw` offset only after every event derived from that record has been delivered to its topic. It SHALL NOT hold records in memory timers, so no record is lost across a crash or rebalance.

#### Scenario: Produce failure
- **WHEN** delivery of a derived event fails
- **THEN** the raw offset is not committed and the record is processed again

#### Scenario: Rebalance
- **WHEN** partitions are revoked
- **THEN** the router has already committed every record it fully processed and holds no unflushed work

### Requirement: Ingest-only replay
The router SHALL provide a replay mode that reads raw records and emits ingest events but never question events.

#### Scenario: Replay old records
- **WHEN** the router runs in ingest-only mode over records that contain bot mentions
- **THEN** zero question events are produced

### Requirement: Gap fill after an outage
The router tooling SHALL provide a gap-fill job that reads channel history for a given window and emits `create` ingest events with routing key `slack.ingest` for the messages it finds, and never question events. Running it over messages already indexed SHALL NOT create duplicate rows. The job SHALL pace its Slack history requests and its event production to a configured rate and SHALL honor Slack's `Retry-After` on rate-limit responses.

#### Scenario: Simulated outage window
- **WHEN** gap fill runs for a window in which events were lost
- **THEN** ingest events exist for every message in the window and indexed content is not duplicated

#### Scenario: Large window
- **WHEN** gap fill covers a window with more messages than one request returns
- **THEN** it pages through the history at the configured pace and does not exceed the configured request rate

### Requirement: Unprocessable raw records do not block the stream
A raw record that cannot be parsed SHALL be logged with its topic, partition, and offset, counted, and committed so it cannot stall the partition. Its content SHALL NOT be logged.

#### Scenario: Corrupt record
- **WHEN** a record is not valid JSON
- **THEN** it is counted, logged with coordinates only, and committed, and later records continue to be processed
