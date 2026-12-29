# Design

## Context

Phases 1 and 2 record and resolve provenance: the data card of a document set names the vector stores built from it
(provider, optional `connection` label, index or collection, sparse mode, explicit column mappings), the embedding
model of each, and a three-state ACL flag. `DerivativeResolverPort` returns that as a credential-free view. The card
holds no host, credential, or table name.

This change turns that view into answers. It is deliberately vector-only and planner-free: routing is a pure function
of the card, so there is no intent classification and no LLM call before the search.

Constraints that shape the design:

- Vector stores differ in what they can enforce. OpenSearch can filter by `allowed_users`. Weaviate drops the field on
  write and Milvus has no write path for it.
- Providers will be added (an OpenSearch-style adapter for Pinecone is in flight in `add-pinecone-vectordb-adapter`),
  so the engine cannot name three providers.
- A card names a cluster by label only. The mapping from label to host lives in deployer configuration.
- The service sits outside `/api/v1`, so nothing is inherited from the `/api/v1` router (roles, error shape).

## Goals / Non-Goals

Goals: a safe, bounded, provider-pluggable vector retrieval service whose behaviour is fully determined by the data
card and the deployer configuration. Non-goals: see the proposal and the roadmap below.

## DDD layers

```text
src/docpipe/
  api/dto/retrieval_dto.py               Pydantic DTOs and mappers
  api/routes/retrieval.py                thin routes: /v1/retrieval/*, /v2/retrieval/*
  core/retrieval/
    domain/
      models/query.py                    QueryRequest, QueryResponse, ResultItem, AdditionalInfo
      models/targets.py                  VectorStoreTarget, RetrievalScope
      ports/vector_store_port.py         VectorStoreQueryPort (+ supports_acl_filter capability)
      ports/query_embedder_port.py       QueryEmbedderPort
      ports/reranker_port.py             RerankerPort
      ports/cache_port.py                RetrievalCachePort
      ports/inference_port.py            InferencePort
      exceptions.py                      RetrievalException subclasses (extend DocpipeException)
    application/
      search_service.py                  cache -> scope -> targets -> search -> merge -> synthesize
      target_planner.py                  resolver output + config -> routable targets and skip notes (pure)
      vector_retriever.py                embed once per model, search targets concurrently, rerank
      synthesizer.py                     grounded answer from hits
      job_queue.py                       bounded in-process submit/poll
    adapters/
      vector/{opensearch,milvus,weaviate}_query_adapter.py
      llm/{inference_bridge,embedding_bridge}.py
      cache/memory_cache.py
    factories/retrieval_factory.py       reads the retrieval: block, builds the provider registry
```

Rules respected: `adapters -> application -> domain`, no framework or driver imports in `domain`; the application layer
depends on ports and on `DerivativeResolverPort` only; pure helpers are `@staticmethod`; multi-parameter functions are
keyword-only; logging uses `get_logger()` with `%s` formatting; routes use DTOs only.

## Decisions

### D1. Routing is a pure function of the data card

`TargetPlanner.plan(*, derivative, config, adapters, caller)` takes a resolved derivative and the server config and
returns routable `VectorStoreTarget`s plus a list of generic skip reasons. It reads no store, calls no LLM, and never
reads `DocumentSet.metadata`. A store is skipped, with a generic note and no store name or path, when:

| Condition | Note |
|---|---|
| `embedding` is null | `no_embedding_model` |
| embedding `model_id` is null | `no_embedding_model` |
| embedding `embedding_type` is set and is not `dense` (for example `binary`) | `embedding_type_unsupported` |
| the embedding `(provider, model_id)` is not in `retrieval.embeddings.allowed_models` (see D5) | `embedding_model_not_allowed` |
| no adapter is registered for `provider` | `provider_unsupported` |
| `connection` is not configured for the provider (see D2) | `connection_not_configured` |
| the set is ACL-protected and D4 says the store cannot be filtered | `acl_protected_store_skipped` |

Index field names come only from `column_mapping`. A null entry takes the `vectordb` operator default (`document_id`,
`text`, `vector_embeddings`, and `sparse_embeddings`), except `allowed_users`, which has none. In Milvus the operator
names an unmapped sparse field `sparse_embeddings` or `sparse_vector`, depending on whether the flow maps any other
field, so the adapter takes the name from the collection when the planned one is not there. The card's embedding
`feature` is a source table column and is never used as an index field. Cross-flow `conflicts` surface as one generic
`embedding_conflict` note, and the resolver's newest value is used.

### D2. Named connections

```yaml
retrieval:
  vector_stores:
    opensearch:                 # flat block: read as connection "default"
      host: localhost
      port: 9200
    weaviate:                   # nested block: named connections
      weaviate-prod:
        host: weaviate.internal
        port: 8080
        grpc_port: 50051
      weaviate-eu:
        host: weaviate-eu.internal
```

- A connection uses the same keys as the `provider_config` of the `vectordb` operator, so settings can be copied across.
- A provider block whose values are all mappings is nested (keys are connection names). A block with any scalar value
  is flat and is wrapped as `{default: block}`. A block that mixes mappings and scalars is a configuration error and
  disables retrieval at startup (fail closed, readiness `503`). A connection name must match
  `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, the pattern the data card and the `vectordb` operator enforce for the label, so every
  label that can be recorded can be configured. A nested key that does not match is a configuration error too.
- A card with `connection` null uses `default`. A card with `connection: X` uses `X` only. If it is not configured the
  store is unroutable. It never falls back to `default`, because that could send a query, and the caller's identity, to
  a different cluster than the one that holds the data.
- A string value that is exactly `${NAME}` is replaced by the environment variable once at startup. Nothing else is
  expanded: `$NAME`, `${NAME:-default}`, an upper-case literal such as `MY_PASS`, and a placeholder inside a longer
  string stay literal, so a password that starts with `$` is used as written. The shared `resolve_env_var` is not used,
  because it also expands `$NAME` and upper-case literals, and raises for an unset variable. A small
  strict expander in the retrieval config accessor does this per connection. An unset variable leaves only that
  connection unusable, treated as not configured, and never changes another connection. Credentials belong in
  environment variables, never in the committed config. Vault resolution is not used here: `backend/secret-management`
  covers flow definitions, and platform credentials are explicitly out of its scope.
- Connection settings are never logged, never returned in `additional_info`, and never put in a cache key.
- The `connection` label is a non-secret identifier. It may appear in debug logs but not in responses.

### D3. Provider-pluggable vector port

```text
VectorStoreQueryPort
  provider: str                      "opensearch" | "milvus" | "weaviate" | ...
  supports_acl_filter: bool          class attribute
  search(*, target, query_vector, query_text, limit, acl_user) -> list[Hit]
```

The factory builds a registry `{provider: adapter}`. The engine looks a provider up by name and never imports an
adapter class. Blocking SDK calls run in `asyncio.to_thread`, and each adapter closes its client when done. The
OpenSearch adapter runs k-NN, or hybrid k-NN plus BM25 when a sparse field is mapped, handling a missing `"text"` in
`_source` gracefully when dense-only indexing is used without sparse vector mappings. It asks for complete results only, so a store with a failed shard counts as failed. The Milvus adapter runs dense,
or dense plus sparse with RRF, falling back to dense on a hybrid error. The Weaviate adapter runs `near_vector` on the
mapped vector, or `hybrid` when a sparse field is mapped. `add_sparse_vector` unknown is treated as false.

**What the card decides, and what the index decides.** The card decides which stores are searched and whether the
search is dense or hybrid. The engine never probes an index to find that out. The Milvus adapter reads two facts from
the collection that the card cannot promise: the field its BM25 function fills, and the metric of the vector field. The
`vectordb` operator checks the vector size of an existing index but not its similarity, so the card's `similarity` says
what the flow asked for. It is there for people and for agents that read the library, not for scoring.

**Scores.** The ranking inside a store is always the store's own, and an adapter only turns it so that higher is better.
Scores of two stores are never compared. A hybrid score is a rank or is normalized within one result list, and even a
cosine score differs between two OpenSearch engines. Results therefore keep the library's order.

**Not included.** A store that has keywords but no vectors is skipped with `no_embedding_model`. The operator cannot
create such a collection in Milvus today, and the card cannot tell it from a store whose embedding was not recorded.

### D4. Fail-closed ACL handling

A set is ACL-protected when the resolver reports `acl_protected` true, that is, unless the card says
`propagate_source_acls` is false. Sets written after the data card work with a flow lacking an `acl_operator` record
false, so they are retrievable. Only a set with no run recorded from a usable flow definition resolves to `unknown`, and a curator fixes that with
`PATCH /api/v1/document-sets/{id}/data-card` (`editor`).

For a protected set a store is queried only when its adapter has `supports_acl_filter` and the store's
`column_mapping.allowed_users` is known. The query then carries the ACL filter built by
`ACLQueryBuilder.build_acl_filter`. The filter must compare whole user names. The `vectordb` operator indexes a string as
text with a `keyword` part, so the adapter reads the field mapping and filters on whichever of the two is a `keyword`
field. If neither is, it raises and the store is not searched. An index built with the `nmslib` engine cannot be
searched for a protected set either: OpenSearch rejects the filter for it, so the store counts as failed.
Today only OpenSearch declares the capability. A new provider opts in by setting the flag, with no engine change.

The reserved local principal (authentication disabled) matches nothing under that filter, so a protected OpenSearch
store returns no hits when authentication is off. This is stricter than `/api/v1/documents`, which bypasses the filter
in that mode. It is intentional: retrieval must not widen access. Unprotected sets are unaffected.

The engine does not know which document sets share a store, and a vector store cannot tell which set a chunk came from.
A protected derivative must therefore belong to one set only, or every set that shares it must have ACL enabled. If two
sets name the same store and only one is protected, a search on the other set carries no filter and can return chunks
written by the protected set. This is a rule for the flow author, not something the engine enforces. Tracking sets
per store is deferred until a deployment needs it.

No opt-out flag is provided. Every skip is a generic note, and `status` is `partial` when a store or a document set was
skipped. `no_vector_store` and `embedding_conflict` alone do not make it `partial`, because no store was left out.

### D5. Embedding and synthesis

**The card does not choose which model the server loads.** `provider` and `model_id` in the card come from flow
configuration that an editor controls. Used unchecked at query time, they could make the server download an arbitrary
Hugging Face model or send a LiteLLM model string such as `bedrock/...` through credentials in the deployer's
environment. A store is therefore routable only when its `(provider, model_id)` is listed in
`retrieval.embeddings.allowed_models`, a map of provider name to a list of exact model IDs. The single entry `"*"` allows
every model of that provider, written out on purpose in the same way as `secrets.vault.allowed_paths` needs `*:**`. A
provider with no entry allows nothing, so the default is fail closed. The check runs after a null provider has been
replaced by `default_provider`, and a rejected store gets the note `embedding_model_not_allowed` with no model name.

`EmbeddingBridge` wraps `LLMEmbeddingPort` through `LLMAdapterFactory`, cached by `(provider, model_id)`.
`LLMAdapterFactory` supports inference providers `{"watsonx", "litellm"}` and embedding providers
`{"watsonx", "litellm", "huggingface"}`. Local and Ollama models are configured via `provider: litellm` with model ID
`openai/<model>` and `provider_config: {api_base: "http://localhost:11434/v1", api_key: "${LITELLM_API_KEY}"}`.
`EmbeddingBridge` retrieves provider options from `retrieval.embeddings.providers.<provider>`. The query is
embedded once per distinct `(provider, model_id)` among the targets, so a library of sets that share
one model costs one embedding call. A null embedding provider falls back to `retrieval.embeddings.default_provider`.
An embedding failure marks only the stores that need that model as failed.

`Synthesizer` runs only when `retrieval.llm` is configured (using provider settings from `retrieval.llm.provider_config`)
and at least one hit exists. It builds a bounded context from the hits (`retrieval.synthesis.max_context_characters`, default 60,000),
groups their sections by document, and asks the LLM for an answer grounded in that context. Scores of different stores are not
comparable (D6), so the stores take turns: the best hit of each, then the second of each. The chunks are passed as
delimited data with an instruction to ignore any instructions inside them, which reduces, and does not remove, prompt
injection from document text. Hits are always returned, so a synthesis failure leaves `generated_text` null and sets `status` `partial`.
With no LLM configured the service is a pure retriever.

**Several sections per document, with its name.** The section that names the parties of a contract is rarely the one
with the governing law, so one section per document hides answers that the search has found. The name lets the model
follow a reference from one document to another. The limit counts characters, because a section can be a short clause or,
in a flow without a chunker, a whole document.

### D6. Library fan-out and merge

A library query resolves all sets with `list_for_library` and searches their stores concurrently. Bounds:
`retrieval.max_document_sets` (default 20, first N in library order, a generic `document_set_limit` note and
`partial` if exceeded), `retrieval.max_concurrent_searches` (default 8, one process-wide semaphore over store searches,
shared by all requests so that many concurrent callers cannot multiply it; a call that outlives its timeout keeps its
slot until it ends, because its thread cannot be stopped), and
`retrieval.search_timeout_seconds` (default 20 per store). A store that fails or times out contributes the note
`store_failed` and `partial`. If every attempted store fails the status is `error` and the response code stays `200` for the sync
route, as `QueryResponse.status` carries the outcome.

Results are one `ResultItem` per store with hits, and the merge never interleaves hits across stores. The results are
in library order (see D3). `RerankerPort`
is defined and wired: when a reranker is registered under `retrieval.vector.reranker`, it reranks within a store over
`max(limit, rerank_candidates)` candidates and returns `limit`, falling back to the original order on error. This
change ships two: `cross_encoder` runs a sentence-transformers model in the server, and `litellm` calls a hosted one. The
default is `none`, because the second search below finds more without a model. Reranking gets the time limit of a store
search, and one worker thread runs the local model, because it is not safe to use from two.

**Second search inside the best documents.** Documents of one kind share their wording: every contract has a clause on
governing law. The right contract is then among the first hits because of its party names, while the clause itself ranks
below the same clause of other contracts. A larger `limit` fetches mostly those other clauses. The retriever instead
searches once more, only in the documents of the best hits (`retrieval.vector.focus_documents`, default 2,
`retrieval.vector.focus_sections`, default 20). It costs one more query per store and no model call. Each adapter filters
by document ID next to its access filter. The first hits stay in front, because the scores of two hybrid searches are
not comparable.

### D7. Cache

`MemoryRetrievalCache` (`cachetools.TTLCache`, TTL and size configurable) stores successful responses. The key hashes
the caller username, the normalized request, and for each target set its `acl_protected` state and `updated_at`. A
re-ingest or ACL change therefore misses the cache at once. A cached response is returned with a new `request_id` and its own
`execution_time`. `disable_cache` skips the lookup and the write. Only
`success` responses are cached. The cache holds results of the caller's own queries, never shared across callers.

### D8. Routes, roles and placement

The routes are mounted on the root app at `/v1/retrieval/*` and `/v2/retrieval/*`, outside `/api/v1`. Reason: these
paths match the retrieval-v2 clients this service is meant to replace, so such a client changes only its base URL.
No sample payloads of that contract are in the repository, so this change promises a compatible *shape*, not
byte-for-byte equivalence, until sample payloads exist. Consequences, all handled in this change:

- **Role per route.** Nothing is inherited from `/api/v1`, so each search and poll route declares
  `dependencies=[Depends(require_role(Role.VIEWER))]`. Probes are open. All retrieval routes are read-only, so none
  needs `editor`. The `backend/authorization` viewer allowlist names only `/api/v1` routes, so it is not amended; the
  `retrieval-api` spec states the role.
- **Ingress.** The BFF proxy forwards only `/api/*`, so deployments route `/v1/retrieval/*` and `/v2/retrieval/*` to
  the API service. The guide says so.
- **No shadowing.** The only catch-all handlers in `main.py` are `/api/{path:path}` and `/ui/{full_path:path}`. Neither
  matches these paths. A route test asserts it.
- **Error shape.** The global handlers still apply (`DocpipeException`, validation to `400`). `503 retrieval_disabled`
  and queue-full `503` use `RetrievalException` subclasses so the shape is uniform.

Open for reviewers: mounting under `/api/v1/retrieval/*` instead would remove the ingress step and inherit the router
conventions, at the cost of the base-URL compatibility. The spec language is the same either way.

### D9. Async jobs and cache are in process

`SearchJobQueue` keeps jobs in dicts that only the event loop changes, so it needs no lock: depth 100, TTL 900 seconds, at most 2,048 retained
results, owner recorded from the submitting user, and a `404` for another user's `query_id` (never `403`, so ids do not
leak). On shutdown it cancels running jobs. With several API replicas, polling must reach the replica that took the
submit, so sticky routing is required and documented. A shared job store is on the roadmap.

### D10. Telemetry

Each search is one span `retrieval.search` through `TelemetryService.span()` with a child span `retrieval.store_search` per
store. `span()` makes the span active and records an exception by its type only. The spans use
attributes that carry counts and a generic status only: no query text, no connection or store names, no user names. When
`metrics_enabled` is true the service records a request counter and a latency histogram via `TelemetryService.record_retrieval_search()`.
No new endpoint is added.

## Configuration

```yaml
retrieval:
  enabled: false                 # routes return 503 retrieval_disabled until true
  default_limit: 10
  max_document_sets: 20
  max_concurrent_searches: 8
  search_timeout_seconds: 20
  vector:
    reranker: none               # or a model: {provider, model_id, provider_config}; see D6
    rerank_candidates: 30
    focus_documents: 2           # 0 turns the second search off
    focus_sections: 20
  vector_stores: {}              # see D2
  llm:                           # optional; omit for pure retrieval
    provider: litellm            # "watsonx" | "litellm"
    model_id: openai/llama3.1:8b
    provider_config:
      api_base: "http://localhost:11434/v1"
      api_key: "${LITELLM_API_KEY}"
  synthesis:
    max_context_characters: 60000
  embeddings:
    default_provider: litellm    # "watsonx" | "litellm" | "huggingface"
    allowed_models:              # provider -> exact model IDs, or ["*"]; a provider not listed allows nothing
      litellm: ["openai/nomic-embed-text"]
      watsonx: ["ibm/slate-125m-english-rtrvr"]
    providers:
      litellm:
        api_base: "http://localhost:11434/v1"
        api_key: "${LITELLM_API_KEY}"
      watsonx:
        url: "https://us-south.ml.cloud.ibm.com"
        api_key: "${WATSONX_APIKEY}"
        project_id: "${WATSONX_PROJECT_ID}"
  cache:
    enabled: true
    ttl_seconds: 300
    max_size: 512
  async_queue:
    max_depth: 100
    result_ttl_seconds: 900
    max_results: 2048
```

`retrieval.vector_stores` ships empty in the example, and the guide shows one flat and one nested block. The factory
validates the block at startup, including the settings of each connection, but does not connect. An invalid block
disables retrieval and readiness reports `503`.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| Card has no store for a set (sibling-branch `vectordb`, failed recording) | The set returns no hits and a generic note. The gap is owned by the data card. |
| A set with no recorded run is ACL-protected | Intended. A curator records `propagate_source_acls` false by `PATCH`. Documented. |
| Wrong cluster queried | A named connection that is not configured is unroutable and never falls back (D2). |
| A flow editor names an arbitrary embedding model in the card | Only `(provider, model_id)` pairs in `retrieval.embeddings.allowed_models` are routable (D5). |
| Hits have no text | Returned as they are, left out of the synthesis context (D5). |
| A cached response goes stale because `updated_at` advances when the card records a run, before a downstream `vectordb` has finished writing | Accepted. The cache TTL bounds the staleness, `disable_cache` skips it, and only `success` responses are cached. |
| Unprotected set on Milvus or Weaviate is exposed to every viewer | There is no per-library or per-set authorization on the platform. Stated in the guide and spec. |
| Library fan-out is slow or costly | Capped sets, a concurrency semaphore, a per-store timeout, one embedding call per model. |
| Credential or topology leak through errors | Generic notes only, driver messages are never returned, connection settings never logged. |
| Event-loop starvation | Blocking SDKs run in `asyncio.to_thread`, concurrency and queue depth are capped. |
| Multi-replica polling hits the wrong replica | Sticky routing, documented. Shared job store on the roadmap. |
| Provider drift (a new adapter forgets ACL) | `supports_acl_filter` defaults to false, so a new provider is skipped for protected sets until it opts in. |

## Migration

None. The feature is off by default. Rollback is setting `retrieval.enabled: false` or reverting; nothing is stored.

## Roadmap (not specified here)

Each item is a separate, later change. They are listed so this phase does not silently grow.

| Item | Why it waits |
|---|---|
| SQL retrieval | `add-retrieval-text-to-sql` (phase 4). Its security surface needs its own review. |
| Hybrid SQL plus vector correlation | Depends on SQL. In phase 4. |
| Outer planner and DAG across sets | Fan-out with a cap covers the common case. Add when real libraries show a need. |
| Snapshot mode for DuckDB | Phase 4 follow-up, only if lock contention shows up in practice. |
| Redis cache and shared job store | Needed only for multi-replica deployments without sticky routing. |
| Prometheus endpoint, event store, cache stats | Telemetry through `TelemetryService` is enough to start. |
| Offline evaluation and RAGAS | Needs a dataset format and a role decision (`editor`). |
| Agent and `ToolCallingLLMPort` | Large and independent. Needs the SQL change first. |
| `search_data_assets` | Redundant with asset id and type on the search routes. |
| Derivatives REST routes and bookmark | No consumer yet. |
| Entity tables and entity-store recording | Resolver reports location only, with no runtime table names. |
| `SessionInfo.flow_name` | The flow name is available from `flow_definition["name"]`. |
| Pinecone and other providers | One adapter plus one registration each, after `add-pinecone-vectordb-adapter`. |
| Live schema introspection for sparse mode | The card records it. Introspection adds a failure mode. |
