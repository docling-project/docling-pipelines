# Proposal

## Why

Docling Pipelines indexes document sets into vector stores (`vectordb` operator: OpenSearch, Milvus, Weaviate) and
groups them into document libraries, but it has no way to ask a question across them. The only query route today is a
single-index OpenSearch lookup (`/api/v1/documents`). Users who build a library cannot search it, and cannot try the
embeddings they just paid for.

This is phase 3 of a four-change stack: data card (`add-document-set-data-card`), derivatives
(`add-document-library-derivatives`), **retrieval (this change)**, then text-to-SQL (`add-retrieval-text-to-sql`).
This change adds the smallest useful retrieval service: embed the question, search the vector stores that the data
card says were built from each document set, optionally rerank, and optionally synthesize a grounded answer. It reads
what phases 1 and 2 record and adds no provenance of its own.

Everything that can wait is deferred (see Non-goals and the roadmap in `design.md`) so this phase stays reviewable.

## What Changes

- **Retrieval engine.** For a document set, or for every document set of a library (fan-out, capped), find the vector
  stores through `DerivativeResolverPort`, embed the question with the model recorded for each store, search the
  stores concurrently, optionally rerank, and optionally synthesize an answer with a configured LLM. No planner and no
  LLM routing: routing is a pure function of the data card.
- **Provider-pluggable vector query port.** OpenSearch, Milvus and Weaviate adapters ship in this change, registered
  by provider name. A provider with no adapter is skipped with a generic note. Adding a provider (for example the
  in-flight Pinecone adapter) needs one adapter and one registration, with no change to the engine.
- **Named connections.** A card names a cluster with `derivative_store.connection`. Connection settings come from
  `retrieval.vector_stores.<provider>.<connection>` in `docling-pipelines-config.yaml`. A flat block is read as the
  connection `default`. A store whose connection is not configured is unroutable and never falls back to `default`.
- **Fail-closed ACL handling.** A document set is ACL-protected unless its data card says
  `propagate_source_acls` is false. For a protected set a store is queried only when its provider can filter by
  `allowed_users` and the store's `allowed_users` column is known. Today only OpenSearch qualifies.
- **REST API.** `retrieval-v2`-shaped routes: synchronous `POST /v1/retrieval/search` (alias `advanced/search`),
  asynchronous `POST /v2/retrieval/search` (alias `advanced/search`) with `GET .../result/{query_id}`, and the probes
  `/v2/retrieval/healthz` and `/v2/retrieval/readyz`. Disabled by default (`503 retrieval_disabled`). Every route
  except the probes requires the `viewer` role, declared per route because the routes sit outside `/api/v1`.
- **Bounded async jobs.** Owner-scoped submit and poll, queue depth 100, result TTL 900 seconds, at most 2,048
  retained results, all in process.
- **Result cache.** In-memory only, keyed by caller, normalized request, and each target set's ACL state and
  `updated_at`.
- **Telemetry.** Spans and metrics through the existing `TelemetryService`. No new metrics endpoint.
- **Configuration and docs.** A `retrieval:` block in `docling-pipelines-config.yaml.example`, `cachetools` as a
  dependency, and `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`.

**Layers affected:** backend-only. New DDD subsystem under `src/docpipe/core/retrieval/`, new routes and DTOs under
`src/docpipe/api/`, route mounting and lifespan wiring in `src/docpipe/api/main.py`. No frontend, BFF proxy, or Redux
changes.

**Affected REST routes:** new `/v1/retrieval/*` and `/v2/retrieval/*` (outside `/api/v1`; reason in `design.md` D8).
No existing route changes.

**Affected operators:** none.

**Affected storage adapters:** read-only query adapters for OpenSearch, Milvus and Weaviate, reusing the installed
client libraries. No ingestion adapter changes.

## Capabilities

### New Capabilities

- `backend/retrieval-api`: the HTTP contract: synchronous search, asynchronous submit and poll, probes, the feature
  gate, queue and TTL bounds, request and response shape, roles and error behaviour.
- `backend/retrieval-engine`: how a question is routed to vector stores from the data card, named connection
  resolution, embedding, concurrent search, reranking, synthesis, fail-closed ACL handling, library fan-out limits,
  and caching.

### Modified Capabilities

None. The `vectordb` `connection` label and the data card are owned by `add-document-set-data-card`, and the
resolver is owned by `add-document-library-derivatives`.

## Dependencies

Implementable only after `add-document-set-data-card` and `add-document-library-derivatives`. Retrieval tests use a
fake `DerivativeResolverPort`, so development can start in parallel once the port exists.

The resolver fields consumed here are `vector_stores[].{provider, connection, path, embedding, add_sparse_vector,
column_mapping, correlatable}`, `acl_state`, `acl_protected`, `purpose`, `summary`, `language`, and `conflicts`. A
`null` value always means unknown, and the engine never invents a value for it, with two stated exceptions: the
`vectordb` operator default column names for null mapping entries (except `allowed_users`), and
`retrieval.embeddings.default_provider` for a null embedding provider.

## Non-goals

- **SQL retrieval.** DuckDB Text-to-SQL and hybrid SQL plus vector correlation are `add-retrieval-text-to-sql`. This
  change never opens a DuckDB file.
- **Query planning across sets.** There is no LLM outer planner and no DAG. A library query searches its sets in
  parallel, up to a cap, and merges the hits.
- **Snapshot mode, Redis cache, a metrics endpoint, an event store, offline evaluation, RAGAS, and an agent.** Listed
  with reasons in the roadmap in `design.md`.
- **Derivatives REST routes and metadata overrides.** Retrieval reads the card through the resolver only.
  `DocumentSet.metadata` is never read for routing or ACL.
- **`search_data_assets`.** Accepting an asset by id and type on the search routes covers the use case.
- **Entity tables.** Entity-store tables are not queried.
- **IBM UDP, Presto, CAMS.** The service does not call external catalogs. `container_id` and `container_type` are
  accepted for client compatibility and ignored.
- **Per-library authorization.** No such model exists on the platform; any viewer can query any library.
- **Replacing `/api/v1/documents`.** Those routes are untouched.

## Impact

- New: `src/docpipe/core/retrieval/`, `src/docpipe/api/routes/retrieval.py`, `src/docpipe/api/dto/retrieval_dto.py`,
  `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`, tests under `tests/unit/core/retrieval/` and
  `tests/unit/api/routes/test_retrieval.py`.
- Changed: `src/docpipe/api/main.py` (mount routers, lifespan), `src/docpipe/api/services/acl_query_builder.py`
  (add `field_name` parameter to `build_acl_filter`), `src/docpipe/utils/infrastructure/telemetry_service.py`
  (add `record_retrieval_search`), `docling-pipelines-config.yaml.example`, `pyproject.toml` and `uv.lock` (`cachetools`).
- Operational: ingress must route `/v1/retrieval/*` and `/v2/retrieval/*` to the API, because the BFF proxy forwards
  only `/api/*`. The async job queue and cache are per process, so several replicas need sticky routing for polling.
