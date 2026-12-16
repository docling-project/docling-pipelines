# Design

## Context

The ingest worker consumes the input topic (`docpipe-input` by default, `docpipe.input` in the Slack profile) using the
`InputEvent` contract (five fields, JSON Schema validated by Schema Registry), and dead-letters to a schema-matched
topic (`harden-event-ingest-worker`). Raw Slack envelopes cannot be carried on that topic, so a router must translate them. The core
Compose stack (`deployments/docker/event-streaming/`) provisions the input topic, its dead-letter topic, and their schema. See proposal.md for
motivation.

## Goals / Non-Goals

**Goals:**
- One contract document for topics, keys, headers, identity, schemas, retention, and access.
- Keys that keep one thread's events ordered on one partition.
- Identity that makes duplicate raw events harmless downstream.

**Non-Goals:**
- Choosing partition counts or broker sizing; both depend on the benchmark and the target cluster.
- Defining how the ingest worker dead-letters; that belongs to `harden-event-ingest-worker`. The answerer publishes its
  own dead-letter records and does not import docpipe.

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

### 5. Each side owns its dead-letter code

The ingest worker's dead-letter builder and error sanitizer are internal to docpipe (`harden-event-ingest-worker`), so
a Slack service cannot import them and should not. The answerer publishes `slack.questions.dlq` with its own small
publisher: the original value bytes under the original key, the same six `x-` header names so tooling reads both topics
alike, and a sanitized error. No schema is registered for `slack.questions.dlq`, and the answerer's producer has no value
serializer, so an undecodable question is stored byte for byte. The replay consumer that reads the ingest dead-letter
topic is specified in `add-slack-kafka-services`.

### 6. No compaction on `slack.raw`

Compaction keeps the latest record per key. Because the key is a thread anchor, compaction would discard earlier
messages of the same thread. Time-based retention is the only supported policy.

### 7. Derived topic keys and the input topic name

`docpipe.input` and `slack.questions` are keyed `<team_id>:<channel_id>:<message_ts>`: the router has already decided
the message, so per-message ordering is what matters downstream, and repeated events for one message (create, edits,
delete) stay on one partition. Dead-letter records keep the original key so a replay lands on the same partition.
This also orders an edit: the router turns one edit into a `delete` followed by an `update` for the same message (decision
11), both keyed `<team_id>:<channel_id>:<message_ts>`, so the delete is always consumed before the update.
The input topic name comes from the existing `KAFKA_INPUT_TOPIC` setting rather than a hard-coded `docpipe.input`,
because the current Compose `.env.example` uses `docpipe-input` and every component must agree. The Slack profile
sets it to `docpipe.input` through its own env file, leaving the existing `.env.example` default (`docpipe-input`)
unchanged so current deployments keep their topic and schema subject. The schema subject follows the topic (`${KAFKA_INPUT_TOPIC}-value`). The ingest
dead-letter topic is created by core, not by the Slack profile (`harden-event-ingest-worker`).

### 8. Question schema is closed and `channel_type` is explicit

The question schema lists eight required fields and forbids additional properties, so a producer typo fails
validation. `channel_type` is always populated because `app_mention` payloads do not carry it. The router uses the envelope value
when present. Otherwise `D` is `im` and `C` is `channel` without a call. A `C` identifier can belong to a private channel
in current workspaces, but that is harmless: the answerer accepts both `channel` and `group`, so the exact label only
matters for excluding `im` and `mpim`, and `D` identifies direct messages reliably. Slack documents `G` as the legacy
private-channel and multi-person DM prefix, so it cannot be classified from the prefix and uses a cached
`conversations.info` lookup, cached by a small cache owned by the router and passed in as a callback, because the
contracts package cannot depend on `docpipe`. A failed lookup fails the record rather than guessing, so no direct-message content is answered because of an outage. The answerer still refuses empty
or unknown values as a second guard.

### 9. Shared helper package for the Slack services only

Key derivation, identity derivation, channel-type derivation, the question schema, and the `xapp-` guard are needed by
the bridge, the router, and the answerer. They live in one dependency-free package `slack_kafka_contracts`
(`services/slack/contracts/`), so the services do not copy them. `services/slack/` is a standalone uv project with its
own `pyproject.toml` and `uv.lock`, so the root workspace, lockfile, and image build are untouched. docpipe does not
import the package, and the ingest worker needs no Slack code.

### 10. Access control is shipped as a file, enforced only where the cluster supports it

The local Compose broker runs without authorization, so least-privilege access cannot be tested there. The change
ships a Kafka ACL definition file and documents how to apply it on an authorization-enabled cluster; the requirement is
scoped to such clusters. The `xapp-` rule is enforceable everywhere, so the router and answerer check their
own configuration at startup and exit when they find the prefix. The ingest worker is stock docpipe and has no such
check, and core gets no forbidden-prefix setting. Instead the Slack Compose file gives the ingest worker an explicit
environment list that cannot contain the app-level token, and runs a small pre-exec script in `services/slack/` that
exits when any variable value starts with `xapp-`, without printing the value.

### 11. Two routing keys: `slack.ingest` and `slack.delete`

The routing key selects the flow, and the ingest worker stays operation-agnostic. Slack events therefore use two keys
instead of the former single `slack`. `create` and `update` events use `slack.ingest`, mapped to the ingest flow
`slack_rag_kafka_milvus.json`. `delete` events use `slack.delete`, mapped to the one-node vector database delete flow
`slack_delete_milvus.json` (`add-slack-message-level-ingest`). The ingest flow stays pure ingest and only the delete flow
removes rows.
An edit that changes text or attached files is two events from one raw `message_changed` record: a `delete` on
`slack.delete`, then an `update` on `slack.ingest`. Ordering comes from the keys. On `slack.raw`, the `message_changed`
envelope is keyed by the nested message's thread anchor (decision 2), the same key as the message it edits, so the
router reads the edit after the original. On the input topic both derived records carry the same
`<team_id>:<channel_id>:<message_ts>` key and the router produces the delete first, so one partition holds them in that
order and a single consumer processes them in order. The event identity (decision 3) already includes the operation, so
the two events of one edit have different ids.
Alternative: one `slack` routing key and a flow that branches on operation. Rejected because the flow engine routes on
the key, and a branching flow would still have to start with an ingest node that has nothing to ingest for a delete.

### 12. Retention defaults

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

1. Add the Slack topics and question schema through the Slack Compose profile under `services/slack/`, layered over the
   core stack.
2. Deploy bridge and router in shadow mode (see `add-slack-kafka-services`).
3. Roll back by stopping those services and removing the Slack profile; no existing topic or schema changes.
