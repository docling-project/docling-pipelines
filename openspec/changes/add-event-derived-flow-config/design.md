# Design

## Context

`EventDispatchService.dispatch()` compiles the saved flow and calls `StreamingOrchestrator.execute()` with the event
under `params["input_event"]`. `FlowBuilder._flow_enrich()` builds each node's configuration as stored configuration
(global, node, override) passed through `resolve_value()` for secret references, then merges runtime parameters, which
stay literal. The vector database operator checks `index_exists()` and either validates the schema or calls
`create_index()`. In the Milvus adapter, `create_collection()` raises when the collection exists and wraps any
create failure as a generic 500. The collection name is read once when the adapter is constructed. See proposal.md for
motivation.

## Goals / Non-Goals

**Goals:**
- One saved flow can write each event to a target chosen from that event, with no new routing mechanism per provider.
- Behavior for flows without placeholders is unchanged.
- Two workers can safely create the same first-time target.

**Non-Goals:**
- Template functions, default values, or conditional logic in placeholders.
- Provider-specific name normalization.
- Routing individual rows of a batch to different targets.

## Decisions

### 1. Double-brace `{{event.<name>}}` syntax

Existing configuration already uses `${ENV}` style substitution and `vault://` references. A distinct double-brace,
namespaced form cannot be confused with either, is easy to find with one pattern, and leaves room for other namespaces
later. Only the exact form `{{event.<identifier>}}` is recognized; any other brace text is left untouched.
Alternative: reuse `${event.channel_id}`. Rejected because it collides with environment substitution rules.

### 2. Resolve secrets first, substitute, then mark the result as resolved

`_flow_enrich()` runs `resolve_value()` on stored configuration, but that is not the whole of secret resolution: each
operator's constructor passes its configuration through the config-resolving step again (`prepare_operator_config`),
which resolves `vault://` text and honors a "already resolved" marker (`ResolvedNodeConfig`). Substituting before that
step would let an event-derived value that begins with `vault://` or contains `${...}` be looked up or expanded. So
the builder does the work in this order for each node: resolve the node's own secret and environment references with
the same helpers the constructor uses, substitute placeholders into the resulting text values (a resolved secret is an
opaque value, not text, so it is untouched), and wrap the result in `ResolvedNodeConfig` so the constructor makes no
second pass. Substitution applies to the isolated deep copy that `_flow_enrich()` builds, so the saved flow is never
modified.
Alternative: substitute into the saved flow before compilation. Rejected because secret resolution would then run
over event-derived text.
Limits: nodes whose operator is untrusted resolve secrets inside an isolated worker, where this ordering cannot be
guaranteed, and the ingest node's provider configuration is re-read from the unresolved flow definition by the
binary-content fetcher. Placeholders in either place fail the attempt with a clear error instead of risking
re-resolution. The flow definition handed to lazy fetchers is therefore never substituted.

### 3. A provider hook for reference variables

The resolver finds the configured source provider from the ingest node and asks it for variables parsed from the
event's `file_reference`. A provider that exposes nothing contributes nothing. The Slack provider parses
`slack://<channel_id>/<kind>/<key>[?thread_ts=<parent_ts>]` with one shared parser that the source adapter also uses.
The parser validates the channel identifier (Slack's format, a `C` or `G` prefix followed by upper-case letters and
digits) and the kind (`thread`, `message`, or `file`), and strips the query before any identifier is formed, so a
reply hint can never change a `source_id` or message key. It exposes `channel_id`. Keeping the parse inside the
provider means the event layer never learns Slack's reference format.
Alternative: put a regular expression in the flow. Rejected because it spreads provider formats across flow JSON.

### 4. Fixed variable set, fail before any operator runs

Variables are `routing_key`, `operation`, `event_id`, and provider variables. An unknown name or an unparsable
reference fails the attempt during graph construction, so the failure follows the normal retry and dead-letter path
(see `harden-event-ingest-worker`) and no operator side effects happen first. Error text names the variable or the
reference problem and never includes configuration values.
Substituted values come from event content, which a user in the source system can influence, and they end up in
collection names, filters, and paths. Besides staying literal (never expanded as secrets or environment references),
they are restricted to 1 to 255 characters of letters, digits, `_`, `-`, `.`, and `:`. Anything else fails the attempt,
naming the variable only. The set covers Slack channel ids, UUIDs, and routing keys, and keeps path separators, quotes,
and whitespace out of every sink. Alternative: escape per sink. Rejected because each sink needs its own rules and a
missed one is an injection.

### 5. Save-time tolerance, runtime validation

Only Weaviate has a collection-name validator today (its capitalization rule); Milvus and OpenSearch have none. This
change adds a Milvus validator (a letter or underscore, then letters, digits, or underscores, at most 255 characters)
and leaves OpenSearch alone, since it has no rule to enforce. Every validator that exists skips a value that still
contains `{{event.`, so a raw placeholder is accepted at save time. After resolution the operator validates the
concrete name with the same provider rule before connecting, so a bad channel identifier fails the attempt without
touching another collection.
Alternative: validate only at runtime. Rejected because it removes useful save-time feedback for ordinary flows.

### 6. Batch entrypoints reject placeholders, independent of validation settings

A placeholder in a batch run would otherwise create an object literally named `slack_{{event.channel_id}}`. The shared
flow validator returns early when `disable_validation` is set, and the same validator also serves save-time
validation, where placeholders must be accepted. So the check is not simply "add a rule to the validator". The
validator gets an explicit flag, `allow_event_placeholders`: true from save-time validation, false from the batch
entrypoints. The batch entrypoints also run the placeholder scan unconditionally, outside the `disable_validation`
early return, so a flow with validation turned off still cannot run a literal placeholder. Streaming execution does
not run that check.

### 7. Race-safe creation by re-checking after conflict

The operator's flow today is check-exists, then create. Two workers can both see "absent". The operator treats a
creation failure as a conflict only when a follow-up existence check says the target now exists, then validates the
schema and continues. Any other creation failure still fails the batch. The creating worker keeps its existing
cleanup of a half-built collection; a worker that did not create the collection never drops it.
Schema validation for an existing Milvus collection loads it (`load_collection`), while creation does not, so the loser
of a race can hit a collection that exists but is not yet loaded or indexed. Two changes close that gap: the creating
path loads the collection as its last step, and the losing path waits within a bounded time (a few short attempts)
for the collection to become usable before validating it; if it never does, the attempt fails and follows the retry
policy.
Alternative: a distributed lock. Rejected because it adds infrastructure for a window that the existence re-check
closes.

## Risks / Trade-offs

- [A winner's collection is created but not loaded when the second worker validates it] -> The creating path loads the
  collection and the loser waits a bounded time; a never-ready collection fails the attempt for retry. The answering
  path separately treats an unindexed collection as not ready (`add-slack-kafka-services`).
- [The winner fails and drops the half-built collection while the second worker is writing] -> The second worker's
  batch fails and is retried; the next attempt recreates it. Bounded by the retry policy.
- [A downstream stage re-resolves a derived value as a secret or environment reference] -> The substituted
  configuration is marked resolved so the constructor skips it, and placeholders in nodes where that cannot be
  guaranteed fail the attempt; both are covered by tests with `vault://` and `${...}` values.
- [A new Milvus connection per event] -> Out of scope; tracked as a separate cost item.
- [Collection count growth with channel count] -> Measured in the rollout benchmark, not designed away here.

## Migration Plan

No data migration. Flows without placeholders are unaffected. A flow adopting the placeholder must be run only through
streaming execution. Rollback is removing the placeholder from the flow; collections already created stay in place.

## Open Questions

- Whether the same placeholder syntax should later be allowed in API-triggered runs with explicit variables. Not
  needed for the Slack-to-Kafka pipeline.
