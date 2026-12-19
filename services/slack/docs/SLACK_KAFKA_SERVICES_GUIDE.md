# Slack Kafka Services Guide

The Slack Kafka services turn Slack Socket Mode events into durable Kafka records, ingest every message through the
docpipe streaming flow, and answer `@mentions` from the indexed content. This guide records the architecture decisions
and shows how to run, test and operate the services. It lives here, next to the code, and the core event-streaming
guide ([`docs/guides/EVENT_STREAMING_GUIDE.md`](../../../docs/guides/EVENT_STREAMING_GUIDE.md)) stays application
neutral and does not link to it.

The decisions come from the OpenSpec change
[`add-slack-kafka-services`](../../../openspec/changes/add-slack-kafka-services/design.md). Topics, keys, headers and the
question schema are in [`SLACK_EVENT_CONTRACTS_GUIDE.md`](SLACK_EVENT_CONTRACTS_GUIDE.md). Day-two operation, alert
thresholds and the staged rollout are in [`SLACK_OPERATIONS_RUNBOOK.md`](SLACK_OPERATIONS_RUNBOOK.md).

Run all commands from the repository root unless a block says otherwise.

## Table of Contents

- [1. Architecture](#1-architecture)
- [2. Project Layout](#2-project-layout)
- [3. Design Decisions](#3-design-decisions)
- [4. Configuration](#4-configuration)
- [5. Run the Stack](#5-run-the-stack)
- [6. Develop and Test](#6-develop-and-test)
- [7. End-to-End Harness](#7-end-to-end-harness)
- [8. Known Limits](#8-known-limits)

---

## 1. Architecture

```mermaid
graph LR
    Slack[Slack Socket Mode] --> Bridge[slack-bridge]
    Bridge --> Raw[(slack.raw)]
    Raw --> Router[slack-router]
    Router --> Input[(docpipe.input)]
    Router --> Questions[(slack.questions)]
    Input --> Worker[docpipe ingest worker]
    Worker --> Milvus[(Milvus)]
    Worker --> InputDlq[(docpipe.input.dlq)]
    InputDlq --> Replay[slack-replay-consumer]
    Replay --> Input
    Questions --> Answerer[slack-answerer]
    Milvus --> Answerer
    Answerer --> Slack
    Answerer --> QuestionsDlq[(slack.questions.dlq)]
    Answerer --> Postgres[(Postgres lease)]
```

| Service | Reads | Writes | Consumer group |
|---|---|---|---|
| `slack-bridge` | Slack Socket Mode (the only holder of the app-level token) | `slack.raw` | none (producer only) |
| `slack-router` | `slack.raw` | `${KAFKA_INPUT_TOPIC}` and `slack.questions` | `slack-router` |
| docpipe ingest worker | `${KAFKA_INPUT_TOPIC}` | Milvus, `${KAFKA_INPUT_TOPIC}.dlq` | the core `KAFKA_GROUP_ID` |
| `slack-answerer` | `slack.questions`, Milvus, Postgres | Slack replies, `slack.questions.dlq` | `slack-answerer` |
| `slack-replay-consumer` | `${KAFKA_INPUT_TOPIC}.dlq` | `${KAFKA_INPUT_TOPIC}` | `slack-replay-consumer` |

The three group ids are fixed because the ACL file grants `Read` on exactly those groups. The services take them from
the `GROUP_ID_*` constants in `slack_common.settings`.

---

## 2. Project Layout

`services/slack/` is a standalone uv project with its own `pyproject.toml`, `uv.lock`, lint, type-check and coverage
configuration. It is not a member of the root workspace, so core carries no Slack dependency.

| Path | Purpose |
|---|---|
| `contracts/` | `slack_kafka_contracts`: keys, headers, identity, routing, channel types, the question schema |
| `common/` | `slack_common`: Kafka builders, settings, logging, health and metrics server, sanitizer, lag sampler |
| `bridge/` | `slack_bridge`: Socket Mode to `slack.raw` |
| `router/` | `slack_router`: classification to ingest and question events, plus the gap-fill job |
| `answerer/` | `slack_answerer`: lease, retrieval, prompt, reply, dead letter; the migration `python -m slack_answerer.migrate` |
| `replay/` | `slack_replay`: dead-letter replay |
| `e2e/` | the end-to-end harness (see section 7) |
| `scripts/` | `register_mappings.py` (flows and event mappings) and `guard_no_xapp.py` |
| `Dockerfile`, `docker-compose.slack-services.yml` | images and the Compose profile |

Dependency rule: the bridge, router, replay consumer and `slack_kafka_contracts` never import docpipe. Only the answerer
may, through the optional `[answerer]` extra, for the inference and embedding ports and flow lookup.

---

## 3. Design Decisions

### Single-purpose services in one standalone project

The services share `common/` and `contracts/` but are separate processes, so each image carries only what it needs. The
bridge, router and replay consumer import Kafka and Slack client libraries only. The answerer has its own small
dead-letter publisher instead of importing docpipe internals. Any manifest change inside `services/slack/` is followed
by `uv lock` there, with manifest and lockfile committed together.

### Bridge: produce, then acknowledge

Each envelope goes to a producer and the Socket Mode acknowledgement is sent from the delivery callback. If delivery
fails the envelope stays unacknowledged and Slack redelivers it. The bridge never inspects content beyond computing
the key and headers the contract requires. The team id of a live `events_api` envelope is in `payload.team_id`;
`slack_common.envelope.contract_envelope()` copies it onto a copy of the envelope, so the key and the `team_id` header
are right while the contract package stays unchanged and the raw text is relayed untouched.

Slack spreads events across all open connections of one app. A shadow bridge that shares an app with the live bot takes
about half of the events from it, so a shadow run needs its own Slack app or a test workspace (see the runbook).

### Router: stateless per record, commit after produce

For each raw record the router classifies, produces zero to two events, waits for delivery, then commits. There is no
in-memory work to lose, so a rebalance needs no special handling. Classification ports `_classify_socket_message` with
three changes: a `message_deleted` becomes a `delete`, direct messages are dropped, and an edit counts as a change when
its text or its set of file ids differs. An edit that counts is two events under one key, a `delete` with routing key
`slack.delete` and then an `update` with `slack.ingest`, so a removed file loses its rows while the ingest flow stays
pure ingest. The mention check runs before the edit rule so an edited `@bot` message is not ingested as content. The
bot's reply footer is one canonical string shared by the answerer, the router and the sample flow's exclude patterns.

### Question identity and deduplication

A message and an `app_mention` for one timestamp both arrive. The router keeps a bounded set of recent keys to
suppress the common duplicate, but correctness does not depend on it: the identity is derived from team, channel and
message timestamp, and the answerer's lease is the backstop. The end-to-end redelivery case restarts the router (which
forgets its set) and still sees exactly one reply.

### Answerer: fail closed on channel, filter in the query

All channels share one collection, so the channel boundary is a row filter with three layers: the filter is built only
from a `channel_id` matching `^[CG][A-Z0-9]+$`, the read port has no unfiltered search, and every returned row is
checked against the question's channel and dropped (and counted) on a mismatch. Only `channel` and `group` types are
answered; `im`, `mpim` and unknown types get a fixed reply and no retrieval. The question schema allows a `D` prefix,
the retrieval pattern does not, so a direct-message identifier can pass the schema and still never reach retrieval.

### Same embeddings as the flow

The answerer builds its embedding client from the embeddings node of the flow mapped to `slack.ingest`, cached by flow id
and a digest of the embeddings configuration and refreshed at most once per interval. A flow that yields binary or
sparse-only vectors is rejected at startup, because it cannot be searched with a dense query vector.

### Event mappings for both routing keys

`scripts/register_mappings.py` saves `slack_rag_kafka_milvus.json` and `slack_delete_milvus.json` as flows and registers
`slack.ingest` and `slack.delete` through the existing REST API. It is repeatable and runs as a one-shot before the router
starts. The path parameter of the mapping endpoints does not accept a dot, so a mapping is found by listing; a mapping
that already points at a different flow is reported as an error rather than updated.

### Lease in Postgres, taken first

The reply lease is a row keyed by team, channel and message timestamp, acquired before any retrieval or model call so
two replicas never both do the expensive work. States are `in_progress` (with an expiry that can be reclaimed) and
`completed` (permanent). Replies carry Slack message metadata naming the question's `message_ts`; on reclaiming an
expired lease only a bot reply with that exact metadata counts as proof of an earlier answer. The table is created by the
answerer's own migration (`python -m slack_answerer.migrate`, version table `slack_answerer_alembic_version`), and a
pruning job removes completed rows older than the topic retention plus a margin.

### Prompt through the inference port with a budget

The prompt is built in memory from excerpts and live thread messages, trimmed to a token budget (lowest-ranked excerpts
first, then the oldest thread messages) and sent through `LLMInferencePort`. Thread context is a bounded time window
before the question, and the prompt says when the limits cut it short. Concurrency is capped, and each partition commits
only the highest offset below which every record is complete.

### Retries and sanitized failure

The answerer retries a bounded number of times, then publishes to `slack.questions.dlq` and posts one generic apology
with a correlation id that is also logged. Reply text never contains exception text. The offset is committed only after
the dead-letter delivery. `slack_common.error_sanitizer` is an independent copy of the core sanitizer (no docpipe import)
and is tested against the same inputs.

### Replay consumer for dead-lettered ingest events

The ingest worker dead-letters a failed event and moves on. The replay consumer reads `${KAFKA_INPUT_TOPIC}.dlq`, skips
placeholder records, drops a record when the source partition holds a later record with the same key, and otherwise
produces the value unchanged under the same key with an incrementing `x-replay-count` up to a maximum, at a configured
rate. A dead-lettered `delete` leaves content searchable, so a metric and a log line surface it.

### Staged rollout, reversible at each step

Shadow bridge on its own app, ingest-only router comparison, answerer cutover with the old bot's answering disabled
first, then retirement after a soak period. The procedure is in the runbook.

---

## 4. Configuration

All configuration is environment variables. Secrets are exported in the shell and are never written into the files in this
repository. Only the bridge receives `SLACK_APP_TOKEN`; the router, answerer and replay consumer refuse to start when it
is present.

| Variable | Used by | Meaning |
|---|---|---|
| `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_*`, `KAFKA_SSL_CA_LOCATION` | all | Kafka connection, same names as the ingest worker |
| `SCHEMA_REGISTRY_URL`, `SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO` | router | Schema Registry for the input and question schemas |
| `KAFKA_INPUT_TOPIC` | router, replay | Input topic name (the router and the replay consumer both default to the core default `docpipe-input`; the Slack profile sets `docpipe.input`) |
| `SLACK_APP_TOKEN` | bridge | App-level token (`xapp-...`), `connections:write` |
| `SLACK_BOT_TOKEN` | router, answerer | Bot token (`xoxb-...`) |
| `SLACK_HEALTH_HOST`, `SLACK_HEALTH_PORT`, `SLACK_LAG_SAMPLE_SECONDS` | all | `/healthz` and `/metrics` server and the lag sampler |
| `SLACK_ROUTER_INGEST_ONLY` | router | Same as `--ingest-only`: emit ingest events, never questions |
| `SLACK_COLLECTION_NAME`, `MILVUS_URI` | answerer | Collection and Milvus endpoint to search |
| `SLACK_VECTOR_DB_PROVIDER` | answerer | Retrieval implementation (`milvus`, the default); any other value stops startup naming it |
| `SLACK_LLM_PROVIDER`, `SLACK_LLM_MODEL_ID` | answerer | Inference provider and model for `LLMInferencePort`; a provider that cannot be created stops startup (no placeholder answers) |
| `DOCPIPE_API_URL`, `DOCPIPE_API_TOKEN` | answerer | docpipe REST API the answerer reads the `slack.ingest` flow from (required to run); the token is optional |
| `DATABASE_URL` or `POSTGRES_URL` | answerer | Lease database (an in-memory lease is used when unset: single replica only) |
| `SLACK_ANSWERER_*` | answerer | Concurrency, lease TTL, minimum score, top-k, retries, token budget |
| `SLACK_REPLAY_*` | replay | Maximum replays and production rate |

`services/slack/.env.slack.example` lists the names the Compose profile reads from the shell or env file. The authoritative list per service is its
`settings.py`; `contracts/tests/test_compose_services.py` checks that the Compose file passes only names the code reads.

---

## 5. Run the Stack

The Slack profile is layered over the core event-streaming stack and the Slack overlay:

```bash
# 1. Secrets, exported in the shell (never written to a file in the repository)
export SLACK_BOT_TOKEN=...     # xoxb-...
export SLACK_APP_TOKEN=...     # xapp-...
export SLACK_POSTGRES_PASSWORD=...

# 2. Build the core image first: the answerer image starts from it
docker compose \
  --env-file deployments/docker/event-streaming/.env --env-file services/slack/.env.slack \
  -f deployments/docker/event-streaming/docker-compose.yml \
  -f services/slack/docker-compose.slack.yml \
  -f services/slack/docker-compose.slack-services.yml build docpipe

# 3. Start everything
docker compose \
  --env-file deployments/docker/event-streaming/.env --env-file services/slack/.env.slack \
  -f deployments/docker/event-streaming/docker-compose.yml \
  -f services/slack/docker-compose.slack.yml \
  -f services/slack/docker-compose.slack-services.yml up -d --build
```

Copy `services/slack/.env.slack.example` to `services/slack/.env.slack` and
`deployments/docker/event-streaming/.env.example` to `.env` first. The `slack-register-mappings` one-shot saves both
flows and registers `slack.ingest` and `slack.delete` before the router starts; running it again changes nothing. The
dead-letter replay consumer is in the `replay` profile (`--profile replay`).

Check each service on its health port: `curl http://localhost:<port>/healthz` and `/metrics` (host ports: bridge 8085
mapped to container port 8081 so it does not collide with Schema Registry on 8081, router 8082, answerer 8083, replay
8084).

---

## 6. Develop and Test

```bash
cd services/slack
uv sync --extra answerer --extra dev      # see pyproject.toml for the extras
uv run pytest                             # unit and contract tests, coverage gate 95%
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Tests that need a container engine (Kafka, Schema Registry, Postgres, Compose rendering) use docker, or podman when
`CONTAINER_ENGINE=podman`, and are skipped when none works or `SLACK_SKIP_CONTAINER_TESTS=1` is set. The unit tests use
fakes (`slack_common.testing`, `slack_bridge.testing`, `slack_router.testing`) in place of mocks of internals.

---

## 7. End-to-End Harness

The end-to-end cases run the real bridge, router, answerer and replay consumer, the real docpipe Kafka listener and
streaming flows, a real Kafka and Schema Registry, and Milvus Lite. Only Slack is replaced: a local HTTP fake
(`e2e/slack_e2e/fake_slack.py`) serves the Web API methods the services call, and a fake Socket Mode connection feeds
the bridge. They take several minutes and are opt in. One command runs all of them:

```bash
cd services/slack
uv run pytest -m e2e --no-cov e2e/tests
```

Each case starts its own Kafka and Schema Registry containers, the real docpipe API with the two flows and mappings
registered by `scripts/register_mappings.py`, and the services it needs. Requirements: a container engine, the
`[answerer]` extra (docpipe) installed, the `BAAI/bge-base-en-v1.5` model cached locally or downloadable, and about
2 GB of free memory.

| Case | What it proves |
|---|---|
| single message | a live-shaped envelope becomes an acknowledged `slack.raw` record, one ingest event and indexed rows |
| redelivery | the same envelopes sent again (Slack) and both consumer groups reset (Kafka) leave one set of rows and one reply |
| ingest-only replay | records produced while the router was down are indexed, and no question event or reply is produced |
| rebalance | a second router joins mid-stream and the first leaves, and no message is lost or indexed twice |
| dead letter | a failed flow is dead-lettered with its key and headers, then replayed unchanged and indexed |
| delete | a `message_deleted` runs the `slack.delete` flow and removes only that message's rows |
| edit | an edit that removes a file leaves only the edited message's rows |

What the harness does not cover: real Slack (rate limits, the real Socket Mode, scopes), a networked Milvus (Milvus Lite
stands in), a real language model (a recording stand-in answers) and Postgres in the pipeline run (an in-memory lease is
used there; the Postgres lease is tested separately against a real Postgres container).

---

## 8. Known Limits

- The benchmarks for Slack calls per minute and per-message ingest cost need a real workspace and production-like
  traffic; they have not been run, and the partition and replica settings are unmeasured defaults.
- The Slack scopes the services need are derived from the code in the runbook and have not been confirmed against a live
  workspace.
- A mapping for `slack.ingest` or `slack.delete` that points at a different flow cannot be changed through the REST API
  (the path parameter rejects a dot); remove it from the mapping storage, then run the one-shot again.
- `--ingest-only` replay shares the `slack-router` group, so replaying old records needs an offset reset first (runbook).
