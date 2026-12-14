# Design

## Context

The ingest worker consumes `docpipe.input` using the `InputEvent` contract (five fields, JSON Schema validated by
Schema Registry). Raw Slack envelopes cannot be carried on that topic, so a router must translate them. The current
Compose stack (`docker/event-streaming/`) provisions one input topic and registers one schema. See proposal.md for
motivation.

## Goals / Non-Goals

**Goals:**
- One contract document for topics, keys, headers, identity, schemas, retention, dead-letter shape, and access.
- Keys that keep one thread's events ordered on one partition.
- Identity that makes duplicate raw events harmless downstream.

**Non-Goals:**
- Choosing partition counts or broker sizing; both depend on the benchmark and the target cluster.
- Defining how services retry; that belongs to each service's capability. This change only fixes what a
  dead-letter record looks like.

## Decisions

### 1. Key on the thread anchor, not the message

The key is `<team_id>:<channel>:<anchor_ts>`. All events of one thread (messages, edits, deletes, file shares) hash to
one partition, so the router sees a thread in order. Keying on the message timestamp would scatter a thread across
partitions and allow an edit to be processed before its original message.
Alternative: key on channel only. Rejected because a busy channel would pin all traffic to one partition.

### 2. Edit and delete anchors come from the nested message

`message_changed` and `message_deleted` envelopes carry the original message inside `message` or `previous_message`.
Using the envelope's own `event.ts` would put an edit on a different partition from the message it edits, so the rules
read the nested thread timestamp first.

### 3. Deterministic UUIDv5 event identity

The router derives `event_id` as a UUIDv5 over `{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}` in a pinned
namespace (`3108deb7-345b-54f6-a26e-75a86c3a533d`, the UUIDv5 of `urn:docpipe:slack-ingest-event:v1` in the URL
namespace). Pinning both the namespace and the template lets independent implementations and replays agree on the id.
Repeating the same raw event reproduces the same id, which lets downstream dedup and replay be idempotent without
shared state. Including the edit timestamp keeps successive edits distinct. A reference vector in the spec
(`T1|C1|1700000000.000100||create`) guards against drift.

### 4. Raw record is the envelope, unmodified

The bridge does no classification. Keeping the value verbatim means a router bug can be fixed and replayed from
`slack.raw` without losing information, which is the reason the topic exists.

### 5. Dead-letter records preserve the original payload

A dead-letter record keeps the original value and adds coordinates and a sanitized error in headers. Operators can
replay it by producing the payload back to the source topic. The value is the original bytes, framing included, written with no serializer, so records that fail
deserialization can be dead-lettered without a schema and replayed unchanged. Error text is sanitized at the producer because dead-letter
topics are read by people with broader access than the service that failed.

### 6. No compaction on `slack.raw`

Compaction keeps the latest record per key. Because the key is a thread anchor, compaction would discard earlier
messages of the same thread. Time-based retention is the only supported policy.

### 7. Derived topic keys and the input topic name

`docpipe.input` and `slack.questions` are keyed `<team_id>:<channel_id>:<message_ts>`: the router has already decided
the message, so per-message ordering is what matters downstream, and repeated events for one message (create, edits,
delete) stay on one partition. Dead-letter records keep the original key so a replay lands on the same partition.
The input topic name comes from the existing `KAFKA_INPUT_TOPIC` setting rather than a hard-coded `docpipe.input`,
because the current Compose `.env.example` uses `docpipe-input` and every component must agree. The Slack profile
default becomes `docpipe.input`, and the schema subject follows the topic (`${KAFKA_INPUT_TOPIC}-value`). The ingest
dead-letter topic is created whether or not the Slack profile is on, because the hardened worker produces to it in any
deployment and automatic topic creation is disabled in the Compose broker.

### 8. Question schema is closed and `channel_type` is explicit

The question schema lists eight required fields and forbids additional properties, so a producer typo fails
validation. `channel_type` is always populated because `app_mention` payloads do not carry it; the router fills it from
the channel identifier prefix (`C` public, `G` private or multi-party, `D` direct) or a lookup. The answerer accepts
only `channel` and `group`, so a missing or unknown value fails closed and no direct-message content is answered.

### 9. Shared helper package, not duplicated code

Key derivation, identity derivation, the dead-letter builder and sanitizer, and the `xapp-` guard are needed by the
router, the bridge, the answerer, and the docpipe worker. They live in one dependency-free package
`slack_kafka_contracts` (`services/slack/contracts/`), a uv workspace member, so docpipe imports it without pulling in
Slack or Kafka client code and the services do not copy it.

### 10. Access control is shipped as a file, enforced only where the cluster supports it

The local Compose broker runs without authorization, so least-privilege access cannot be tested there. The change
ships a Kafka ACL definition file and documents how to apply it on an authorization-enabled cluster; the requirement is
scoped to such clusters. The `xapp-` rule is enforceable everywhere, so each non-bridge service checks its own
configuration at startup and exits when it finds the prefix.

### 11. Retention defaults

Seven days for the working topics and fourteen for dead-letter topics, both configurable. Seven days covers a weekend
plus margin for replay after a defect; the gap-fill job in the router covers anything older. A shorter window narrows
how long deleted Slack content remains in Kafka. These figures are starting defaults, not measured requirements.

## Risks / Trade-offs

- [A hot thread concentrates load on one partition] -> Acceptable at expected volumes; revisit if the benchmark shows
  skew.
- [Raw topic holds full message text, including later-deleted messages, until retention expires] -> Keep retention
  short, restrict read access to the router principal, and document the exposure.
- [Contract drift between services] -> One spec owns the contract and each service spec references it.

## Migration Plan

1. Add the Slack topics and question schema to the Compose stack behind a Slack profile.
2. Deploy bridge and router in shadow mode (see `add-slack-kafka-services`).
3. Roll back by stopping those services and removing the Slack profile; no existing topic or schema changes.
