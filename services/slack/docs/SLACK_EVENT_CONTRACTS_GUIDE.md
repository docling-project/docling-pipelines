# Slack Kafka Event Contracts Guide

Kafka-level contract shared by the Slack bridge, router, docpipe ingest worker, answerer, and dead-letter replay
consumer, plus the Compose profile that provisions it locally. The contract is specified in
[`openspec/changes/add-slack-kafka-event-contracts`](../../../openspec/changes/add-slack-kafka-event-contracts/specs/backend/slack-event-contracts/spec.md).
This guide is the operator view. The core event-streaming guide
([`docs/guides/EVENT_STREAMING_GUIDE.md`](../../../docs/guides/EVENT_STREAMING_GUIDE.md)) stays Slack-free.

Run all commands from the repository root unless a block says otherwise.

## Table of Contents

- [1. Topics, Keys, and Retention](#1-topics-keys-and-retention)
- [2. Start the Layered Stack](#2-start-the-layered-stack)
- [3. Access Control (Kafka ACLs)](#3-access-control-kafka-acls)
- [4. Slack App-Level Token Isolation](#4-slack-app-level-token-isolation)
- [5. Develop and Test](#5-develop-and-test)
- [6. Notes for the Services](#6-notes-for-the-services)

---

## 1. Topics, Keys, and Retention

| Topic | Producer | Consumer | Record key | Value | Default retention |
|---|---|---|---|---|---|
| `slack.raw` | bridge | router | `<team_id>:<channel>:<anchor_ts>`, `<team_id>:system`, or `unknown:system` | Socket Mode envelope, unmodified | 7 days |
| `${KAFKA_INPUT_TOPIC}` (`docpipe.input` in the Slack profile) | router, replay consumer | ingest worker | `<team_id>:<channel_id>:<message_ts>` | `InputEvent` JSON | 7 days |
| `${KAFKA_INPUT_TOPIC}.dlq` | ingest worker | replay consumer | key of the original record | `InputEvent` JSON | 14 days |
| `slack.questions` | router | answerer | `<team_id>:<channel_id>:<message_ts>` | Question event (JSON schema v1) | 7 days |
| `slack.questions.dlq` | answerer | none (manual operations) | key of the original record | original value bytes, no schema | 14 days |

- Every component takes the input topic name from `KAFKA_INPUT_TOPIC`; none hard-codes it.
- Retention is time-based only. Log compaction is never enabled on `slack.raw`, because its key is a thread anchor and
  compaction would discard earlier messages of the same thread.
- Retention is configurable with `SLACK_WORKING_RETENTION_MS` and `SLACK_DLQ_RETENTION_MS` in `.env.slack`. The
  partition count of the three `slack.*` topics is `SLACK_TOPIC_PARTITIONS` (default `1` locally).

### Raw record headers (`slack.raw`)

| Header | Value |
|---|---|
| `envelope_id` | Socket Mode `envelope_id` |
| `team_id` | `envelope.team_id`, then `payload.team.id`, then `unknown` |
| `received_at` | UTC ISO-8601, for example `2026-01-02T03:04:05.678901Z` |
| `retry_num` | Socket Mode `retry_attempt` as a string, `0` when absent |
| `retry_reason` | Socket Mode `retry_reason`, empty string when absent |

### Raw record key anchor

| Envelope | Anchor timestamp |
|---|---|
| message, `file_share`, `thread_broadcast`, `app_mention` | `event.thread_ts`, otherwise `event.ts` |
| `message_changed` | `event.message.thread_ts`, otherwise `event.message.ts` (never `event.ts`) |
| `message_deleted` | `event.previous_message.thread_ts`, otherwise `event.deleted_ts` |
| anything else, or no channel or anchor | key is `<team_id>:system` (`unknown:system` without a team) |

### Routing keys and edit ordering

| Operation | Routing key | Flow |
|---|---|---|
| `create`, `update` | `slack.ingest` | `slack_rag_kafka_milvus.json` |
| `delete` | `slack.delete` | `slack_delete_milvus.json` |

An edit that changes text or attached files is a `delete` followed by an `update`. Both carry the same key
`<team_id>:<channel_id>:<message_ts>`, so Kafka keeps them on one partition in order. Their `event_id` values differ
because the operation is part of the identity.

### Deterministic `event_id`

`event_id` is a UUIDv5 over `{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}` in the namespace
`3108deb7-345b-54f6-a26e-75a86c3a533d` (the UUIDv5 of `urn:docpipe:slack-ingest-event:v1` in the URL namespace).
`edit_ts` is empty for an unedited message. Reference vector: `T1|C1|1700000000.000100||create` maps to
`ab143469-af75-559c-a896-741ca877c519`.

### Question event and channel type

The question schema is [`question_event.v1.json`](../contracts/slack_kafka_contracts/schemas/question_event.v1.json):
eight required fields (`schema_version`, `team_id`, `channel_id`, `channel_type`, `user_id`, `message_ts`, `thread_ts`,
`question_text`), no additional properties, registered as subject `slack.questions-value`. `channel_type` is one of
`channel`, `group`, `im`, `mpim`; the answerer answers only `channel` and `group`. The router uses the envelope value,
then `D` as `im` and `C` as `channel` without a lookup, and a caller-cached `conversations.info` lookup for `G` and
unknown prefixes. A failed lookup fails the record.

---

## 2. Start the Layered Stack

The Slack profile layers over the core stack. Compose resolves relative paths against the first `-f` file, so keep
the core file first.

```bash
cp -n deployments/docker/event-streaming/.env.example deployments/docker/event-streaming/.env
cp -n services/slack/.env.slack.example services/slack/.env.slack
docker compose \
  --env-file deployments/docker/event-streaming/.env --env-file services/slack/.env.slack \
  -f deployments/docker/event-streaming/docker-compose.yml -f services/slack/docker-compose.slack.yml \
  up --build -d
```

To provision only Kafka, Schema Registry, the topics, and the schemas (no application containers):

```bash
docker compose \
  --env-file deployments/docker/event-streaming/.env --env-file services/slack/.env.slack \
  -f deployments/docker/event-streaming/docker-compose.yml -f services/slack/docker-compose.slack.yml \
  up -d register-schema slack-register-schema
```

What the overlay adds:

- `slack-kafka-init` creates `slack.raw`, `slack.questions`, and `slack.questions.dlq` with their retention, and
  re-applies the retention to the core input topic and its dead-letter topic. It runs after the core `kafka-init`.
- `slack-register-schema` registers the question schema as `slack.questions-value`. The ingest worker (`docpipe`) and
  every later Slack service start only after it completes.
- `docpipe` runs behind `services/slack/scripts/guard_no_xapp.py` (see section 4).

### Verify topics and retention

```bash
docker compose \
  --env-file deployments/docker/event-streaming/.env --env-file services/slack/.env.slack \
  -f deployments/docker/event-streaming/docker-compose.yml -f services/slack/docker-compose.slack.yml \
  exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --describe
```

Expect `retention.ms=604800000` on `slack.raw`, `slack.questions`, and `docpipe.input`, `retention.ms=1209600000` on
`slack.questions.dlq` and `docpipe.input.dlq`, and `cleanup.policy=delete` on the `slack.*` topics.

### Verify the schema subjects

```bash
curl -fsS http://localhost:8081/subjects
```

Expect `docpipe.input-value`, `docpipe.input.dlq-value`, and `slack.questions-value`.

### Core stack alone

Without the overlay the core stack creates only the input topic, its dead-letter topic, and their schema, with the
core default `docpipe-input` and no `slack.*` topic. Use the core env file only:

```bash
docker compose --env-file deployments/docker/event-streaming/.env \
  -f deployments/docker/event-streaming/docker-compose.yml up -d register-schema
docker compose --env-file deployments/docker/event-streaming/.env \
  -f deployments/docker/event-streaming/docker-compose.yml \
  exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
```

---

## 3. Access Control (Kafka ACLs)

[`acl/kafka-acls.yaml`](../acl/kafka-acls.yaml) defines least-privilege access for the five service principals:

| Principal | Reads | Writes |
|---|---|---|
| `User:slack-bridge` | none | `slack.raw` |
| `User:slack-router` | `slack.raw` | `${KAFKA_INPUT_TOPIC}`, `slack.questions` |
| `User:docpipe-ingest-worker` | `${KAFKA_INPUT_TOPIC}` | `${KAFKA_INPUT_TOPIC}.dlq` |
| `User:slack-answerer` | `slack.questions` | `slack.questions.dlq` |
| `User:slack-replay-consumer` | `${KAFKA_INPUT_TOPIC}.dlq`, `${KAFKA_INPUT_TOPIC}` | `${KAFKA_INPUT_TOPIC}` |

Consumers also get `Describe` on their topics and `Read` on their own consumer group.

**The file is not enforced by the local Compose broker**, which runs without an authorizer, and it is not needed to
start the local stack. Apply it to a cluster with authorization enabled. Preview the `kafka-acls.sh` commands first:

```bash
KAFKA_INPUT_TOPIC=docpipe.input KAFKA_GROUP_ID=docpipe-event-consumer \
  uv run --project services/slack --extra ops python services/slack/scripts/apply_kafka_acls.py \
  --bootstrap-server broker.example:9093 --dry-run
```

Then run it without `--dry-run`, passing the admin client properties and the path to `kafka-acls.sh`:

```bash
KAFKA_INPUT_TOPIC=docpipe.input KAFKA_GROUP_ID=docpipe-event-consumer \
  uv run --project services/slack --extra ops python services/slack/scripts/apply_kafka_acls.py \
  --bootstrap-server broker.example:9093 --command-config admin.properties --kafka-acls /opt/kafka/bin/kafka-acls.sh
```

Consumer group names `slack-router`, `slack-answerer`, and `slack-replay-consumer` are part of the contract.

---

## 4. Slack App-Level Token Isolation

Only the bridge may hold the Slack app-level token (`xapp-`).

- The router and answerer call `slack_kafka_contracts.assert_no_app_token(config)` at startup. It raises
  `AppTokenConfiguredError` naming the offending configuration keys, never the values.
- The ingest worker is stock docpipe. In the Slack Compose file it gets an explicit `environment:` map (inherited from
  the core file, with no `env_file` and no host pass-through) and runs behind
  `services/slack/scripts/guard_no_xapp.py`. The guard exits with status 78 when any environment value, command
  argument, or `*_FILE` secret starts with `xapp-`, prints only the variable name, and otherwise replaces itself with
  the worker command (`os.execvp`).

Try the guard locally (the value below is a fake token-shaped string built at run time):

```bash
python3 services/slack/scripts/guard_no_xapp.py -- echo worker-started
SLACK_APP_TOKEN="$(printf 'xapp-%s' fake-value)" python3 services/slack/scripts/guard_no_xapp.py -- echo worker-started
```

The first command prints `worker-started`. The second prints a refusal that names `SLACK_APP_TOKEN` and exits with
status 78.

---

## 5. Develop and Test

`services/slack/` is a standalone uv project (own `pyproject.toml` and `uv.lock`, not a root workspace member). The
`slack_kafka_contracts` package at `services/slack/contracts/` has no runtime dependencies and does not import
`docpipe`; `docpipe` does not import it.

```bash
cd services/slack
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Container-level tests (guard in a container, `kafka-topics --describe` against a real broker) run when a container
engine is usable and are skipped otherwise. Set `CONTAINER_ENGINE=podman` to prefer podman, or
`SLACK_SKIP_CONTAINER_TESTS=1` to skip them. The Compose rendering test uses `docker compose`, falling back to
`podman compose`, and is skipped when neither works.

---

## 6. Notes for the Services

Points the bridge, router, answerer, and replay consumer must honour that this contract package does not enforce:

- **Dead-letter headers:** `slack_kafka_contracts.DLQ_HEADER_NAMES` lists the six `slack.questions.dlq` header names
  (`x-source-topic`, `x-source-partition`, `x-source-offset`, `x-failed-at`, `x-error-class`, `x-error-message`).
  Use it instead of repeating the literals.
- **Team identifier:** `resolve_team_id` follows the contract (`envelope.team_id`, then `payload.team.id`, then
  `unknown`). Slack Socket Mode `events_api` envelopes carry the workspace id in `payload.team_id`, so the services
  call `slack_common.envelope.contract_envelope()` first: it copies `payload.team_id` to `envelope.team_id` on a copy
  of the envelope, and the contract itself is unchanged. The bridge relays the raw text untouched and only derives
  the `team_id` header and the key from the copy; the router does the same when it builds identifiers.
- **Consumer groups:** use the group ids `slack-router`, `slack-answerer`, and `slack-replay-consumer`, because the ACL
  file grants `Read` on exactly those groups. The services take them from the `GROUP_ID_*` constants in
  `slack_common.settings`, and a test fails if the constants and `acl/kafka-acls.yaml` disagree.
