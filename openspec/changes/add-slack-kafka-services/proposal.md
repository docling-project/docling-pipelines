# Proposal

## Why

Slack events are visible to this system only over one Socket Mode connection inside an example script, which classifies,
ingests, and answers on a single worker thread. Nothing records events, so a crash or restart loses them, ingest and
answering cannot scale or fail independently, and answers read an unscoped collection. The work splits into
three deployable services around Kafka, using the topic and event contracts from `add-slack-kafka-event-contracts` and
the hardened worker, event-derived configuration, and message-level ingest from the other changes in this set.

## What Changes

- A **bridge** holds the Socket Mode connection and produces every envelope to `slack.raw`, acknowledging Slack only
  after Kafka confirms delivery.
- A **router** turns raw envelopes into ingest events and question events, commits only after its outputs are
  durable, and offers an ingest-only replay mode and a paced gap-fill job. It never ingests an edited bot mention, and
  re-ingests an edit when its text or attached files change.
- An **answerer** answers from the asking channel's own collection (channel and private-channel questions only) plus
  live thread context, takes its lease before doing any work, correlates replies to questions through Slack message
  metadata, commits offsets only through completed records, and dead-letters persistent failures.
- The dedicated streaming sample flow, `sample_flows/use_cases/slack_rag_kafka_milvus.json` (created earlier, with a
  per-channel collection), gains the canonical footer exclusion.
- The three services live in a new top-level directory, a uv workspace member next to the shared contracts package,
  separate from `src/docpipe/`.
- Rollout is staged: shadow bridge, ingest-only router, then answerer cutover and retirement of the in-process mode.

## Capabilities

### New Capabilities

- `backend/slack-bridge`: Durable relay of Socket Mode envelopes to Kafka.
- `backend/slack-router`: Classification, event derivation, replay, and gap fill.
- `backend/slack-answerer`: Channel-scoped retrieval-augmented answering with exactly-once-style replies.

### Modified Capabilities

- `backend/slack-rag-bot`: Records that the in-process Socket Mode path is superseded by these services and that its
  thread-level collections must not be shared with message-level rows.

## Non-goals

- No change to the Kafka contracts, the ingest worker, or the ingest source; those are in the other changes.
- No direct message support and no cross-channel answers in v1.
- No collision handling across workspaces: collection names omit `team_id`, so Enterprise Grid and Slack Connect
  deployments are out of scope for v1.
- No ingest debounce and no per-thread timers in the router.
- No external command-line assistants in the answerer; synthesis uses the inference port.
- No vector database other than Milvus for answering in v1, though retrieval sits behind a port.
- No production cluster provisioning, dashboards as code, alert definitions, or alert routing; the runbook only
  suggests thresholds for the exported metrics.
- No Slack Events API webhook mode; Socket Mode only.

## Impact

**Layer: backend-only.** New top-level directory for the three services and their shared helpers (a uv workspace
member with its own `pyproject.toml` and lint, type-check, and coverage configuration, followed by `uv lock`), new
console scripts and container build targets, new environment settings for each service, a Postgres table for answer
leases (with its own migration and a pruning job), an edit to the sample flow, and edits to `examples/slack_rag_bot.py`, `scripts/slack_bot.sh`, and docs at retirement.
The answerer depends on the `docpipe`
library for the inference port, embeddings, flow lookup, and secret resolution; the bridge and router do not. No REST
routes, Redux slices, or operators change.
