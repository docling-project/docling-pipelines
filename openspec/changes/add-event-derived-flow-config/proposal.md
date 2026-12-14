# Proposal

## Why

The Slack-to-Kafka pipeline needs one saved flow that writes each Slack channel's messages to that channel's own vector
collection. Today a flow's target collection is a fixed string read once when the vector-store adapter is built, and
a Kafka event carries only five fields, so the worker cannot route by channel. The in-process Slack bot works around
this by patching the compiled flow in memory, which the Kafka ingest worker cannot do. A generic, provider-neutral
way to derive node configuration from the event removes the need for a flow and mapping per channel.

## What Changes

- Streaming execution resolves `{{event.<name>}}` placeholders in node configuration from the event being processed.
  Each node's secret and environment references are resolved first, then placeholders are substituted, and the result
  is marked as resolved so a derived value is never re-read as a secret or environment reference.
- Source providers can expose named variables parsed from a file reference; the Slack provider exposes `channel_id`
  through one shared reference parser that validates the channel and kind and ignores the reply-hint query.
- The vector database operator validates a resolved target name against its provider's rules before writing (a new
  Milvus validator is added, Weaviate's exists, OpenSearch is untouched), and creating the same collection from two
  workers at once is safe, including loading the collection after creation.
- Batch execution rejects flows that contain event placeholders instead of writing to a literal placeholder name, even
  when validation is disabled, while save-time validation still accepts them.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/streaming-orchestrator`: Adds event-derived configuration resolution for each event attempt.
- `backend/ingest-source-operator`: Adds provider-exposed reference variables, implemented first for Slack.
- `backend/vectordb-operator`: Adds resolved-name validation and race-safe collection creation.
- `backend/flow-execution-engine`: Adds rejection of event placeholders outside streaming execution.

## Non-goals

- No provider-specific name normalization or template functions (such as lower-casing); a template author writes the
  form each provider accepts.
- No change to the five-field `InputEvent` shape.
- No per-row routing inside one batch run; one event maps to one resolved configuration.
- No OpenSearch or Weaviate verification of per-channel routing in this change; Milvus is the supported provider for
  v1, and other providers inherit the validation requirement only. No new OpenSearch name validator is added.
- No placeholder support in the ingest node's provider configuration or in untrusted custom operators; those attempts
  fail with a clear error.
- No reuse of vector-store clients across events; that cost item is tracked separately.

## Impact

**Layer: backend-only.** Affected code is the streaming runtime under `src/docpipe/core/orchestration/streaming/`, the
Slack source adapter's reference parsing (`core/operators/ingest/adapters/outbound/sources/slack/`), the vector
database operator and its Milvus index creation path, and flow validation. No REST routes, Redux slices, or storage
adapters change. This change creates the streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json`; the
later Slack changes extend it. Existing flows without placeholders behave exactly as before.
