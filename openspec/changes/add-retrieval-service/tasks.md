# Tasks

Prerequisite: `add-document-set-data-card` and `add-document-library-derivatives` are implemented (the card records
`connection`, and `DerivativeResolverPort` exists). Until then, develop against a fake resolver.

Each task is at most 2 hours and ordered by dependency.

## 1. Dependencies and configuration

- [x] 1.1 [backend] Add pinned `cachetools` to `[project.dependencies]`, run `uv lock`, then `uv pip install -e ".[dev]"`. Verify: `uv run python -c "import cachetools"` succeeds and `pyproject.toml` and `uv.lock` change together.
- [x] 1.2 [backend] Add the `retrieval:` block (disabled, empty `vector_stores`, limits, `async_queue`, `cache`, `embeddings.default_provider`, `embeddings.allowed_models`, `embeddings.providers`, `llm.provider_config`, `synthesis`) to `docling-pipelines-config.yaml.example`. Verify: the file loads with `DocpipeConfigLoader` in a unit test.
- [x] 1.3 [backend] Add the typed config accessor `core/retrieval/factories/config.py`: defaults, bounds, strict `${NAME}` expansion of whole values only (a small strict expander, not `resolve_env_var`; `$NAME`, `${NAME:-default}`, and upper-case literals stay literal), flat versus nested `vector_stores` normalization into `{provider: {connection: settings}}`, rejection of a mixed block, rejection of a connection name that does not match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, and validation of `embeddings.allowed_models` (a map of provider to a list of strings, `"*"` allowed, a missing block means nothing is allowed). Verify: unit tests for flat, nested, mixed, an unresolved variable (only that connection unusable, the others unchanged), a password starting with `$` and an upper-case literal both used as written, defaults, and a malformed `allowed_models`.
- [x] 1.4 [backend] Add `record_retrieval_search(*, duration_seconds, status)` to `TelemetryService` and extend `ACLQueryBuilder.build_acl_filter(*, username, field_name="allowed_users")` to accept custom field names. Verify: unit tests in `tests/unit/utils/infrastructure/test_telemetry_service.py` and `tests/unit/api/services/test_acl_query_builder.py`.

## 2. Domain

- [x] 2.1 [backend] Add query models in `domain/models/query.py` (`QueryRequest` with query length bounded to 2,048, `QueryResponse`, `ResultItem`, `AdditionalInfo`, note-code enum). Verify: model unit tests for target exclusivity and limit bounds.
- [x] 2.2 [backend] Add `domain/models/targets.py` (`VectorStoreTarget` with field names, `acl_user`, embedding spec) and `domain/exceptions.py` (`RetrievalDisabledException`, `QueueFullException`, `RetrievalException` extending `DocpipeException`). Register `RETRIEVAL_DISABLED = "retrieval_disabled"`, `RETRIEVAL_QUEUE_FULL = "retrieval_queue_full"`, `QUERY_TIMEOUT = "query_timeout"`, and `QUERY_NOT_FOUND = "query_not_found"` in `exceptions/error_codes.py` and `api/dto/error_dto.py`. Verify: `uv run mypy src/docpipe/core/retrieval/domain` passes.
- [x] 2.3 [backend] Add ports: `VectorStoreQueryPort` (with `supports_acl_filter`, default false), `RerankerPort`, `RetrievalCachePort`. Verify: `grep -rn "import" src/docpipe/core/retrieval/domain` shows no framework or driver imports.

## 3. Target planning

- [x] 3.1 [backend] Implement `TargetPlanner` (pure, `@staticmethod`): skip rules and notes for embedding, embedding type (a set non-dense `embedding_type` such as `binary` is skipped with `embedding_type_unsupported`, a null type stays routable), provider, connection, and conflicts; an embedding `(provider, model_id)` that is not in `retrieval.embeddings.allowed_models` is skipped with `embedding_model_not_allowed` after a null provider is replaced by `default_provider`; column defaults; `connection` null uses `default` and a named connection never falls back. Verify: unit tests for each skip reason, mapping defaults, card `feature` not used as an index field, an unmapped connection with a `default` present, a model not in the allowlist, a provider with no allowlist entry, and a `"*"` entry.
- [x] 3.2 [backend] Add the ACL rule to `TargetPlanner`: protected sets keep only filterable providers with a known `allowed_users` column. Verify: unit tests for protected, unprotected, unknown, unmapped column, and a provider without the capability.

## 4. Adapters

- [x] 4.1 [backend] Implement `OpenSearchVectorQueryAdapter` (k-NN, hybrid with BM25, `ACLQueryBuilder.build_acl_filter` using `store.column_mapping.allowed_users`, `supports_acl_filter = True`, graceful missing `"text"` in `_source`, client closed). Verify: unit tests with a mocked client, including the local principal matching nothing and custom mapped ACL column.
- [x] 4.2 [backend] Implement `MilvusVectorQueryAdapter` (dense, hybrid with RRF, dense fallback). Verify: unit tests with a mocked client for hybrid, fallback, and field names.
- [x] 4.3 [backend] Implement `WeaviateVectorQueryAdapter` (`near_vector` and `hybrid` on the named vector, client closed in `finally`). Verify: unit tests with a mocked client.
- [x] 4.4 [backend] Implement `InferenceBridge` and `EmbeddingBridge` over `LLMInferencePort` and `LLMEmbeddingPort` with `asyncio.to_thread`, reading provider configs from `retrieval.llm.provider_config` and `retrieval.embeddings.providers.<provider>`, and embedding cache by `(provider, model_id)`. `TargetPlanner` (3.1) has already replaced a null provider with `default_provider`. Verify: unit tests for caching and for the settings each adapter gets.
- [x] 4.5 [backend] Implement `MemoryRetrievalCache` over `cachetools.TTLCache`. Verify: unit tests for TTL, max size, and only `success` stored.

## 5. Application

- [x] 5.1 [backend] Implement `VectorRetriever`: embed once per distinct model, one process-wide semaphore shared by all requests (created at service start, not per request), per-store timeout, containment of failures, optional reranker with fallback, sanitized errors. Verify: unit tests for shared model, the semaphore limit holding across two concurrent requests, one failing store, timeout, reranker error, and a driver error containing a password.
- [x] 5.2 [backend] Implement `Synthesizer` with the context bound and the sections grouped by document. Only hits with text enter the context. Verify: unit tests for no LLM, LLM failure, the chunk limit, all hits without text (no LLM call, no `partial`), and mixed hits.
- [x] 5.3 [backend] Implement `SearchService`: scope resolution (set or library with `max_document_sets`), planner, retriever, merge and ordering, status rules, cache key with `acl_protected` and `updated_at`, telemetry spans and metrics. Verify: unit tests for status mapping, order, cache hit, invalidation by `updated_at`, per-caller isolation, and span attributes without query text.
- [x] 5.4 [backend] Implement `SearchJobQueue`: depth 100, TTL 900 seconds, 2,048 results, owner scoping, cancel on shutdown. Verify: unit tests for each limit, expiry with a fake clock, and a cross-user poll returning not found.
- [x] 5.5 [backend] Implement `RetrievalServiceFactory` building the provider registry and the service from the config accessor; invalid config yields a disabled, not-ready service. Verify: unit tests for enabled, disabled, and invalid.

## 6. REST API

- [x] 6.1 [backend] Add `api/dto/retrieval_dto.py` (request with query length bounded to 2,048 chars, `searchConfig` alias, extra fields ignored, response, error) and mappers. Verify: DTO unit tests including ignored compatibility fields.
- [x] 6.2 [backend] Add the synchronous routes in `api/routes/retrieval.py` with `require_role(Role.VIEWER)` on each and the `503 retrieval_disabled` gate. Verify: route tests for 200, 400, 401, 404, 503, and a viewer-only caller.
- [x] 6.3 [backend] Add the asynchronous submit and poll routes (aliases included) and the two open probes. Verify: route tests for 202, 200, 404 (unknown, expired, other user), 500 generic body, queue-full 503, and probes without credentials.
- [x] 6.4 [backend] Mount the routers and wire lifespan startup and shutdown in `api/main.py`. Verify: a test that `/v1/retrieval/search` is not handled by the `/api/{path}` proxy or the `/ui` fallback.

## 7. Docs

- [x] 7.1 [backend] Write `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`: enabling, flat and nested `vector_stores` with environment variables for credentials, named connections and the no-fallback rule, the `embeddings.allowed_models` allowlist and its fail-closed default, ACL behaviour (unknown set, authentication disabled, per-provider filtering, and the shared-store rule: a protected derivative belongs to one set only, or every set sharing it has ACL enabled), the `${NAME}`-only placeholder form for connection values, no per-library authorization, ingress routing outside `/api/*`, sticky routing for polling, request and response examples, the roadmap link. Verify: links are relative and code fences have language tags.

## 8. Accuracy
- [x] 8.1 [backend] Return `document_name` with each hit: `ColumnMapping`, `VectorStoreTarget`, the three adapters and the DTO. Verify: adapter tests for a store with and without the field.
- [x] 8.2 [backend] Search again inside the documents of the best hits, with a document filter in the three adapters that keeps the access filter. Verify: unit tests for order, limits, failure and quoting, and the integration tests against the real stores.
- [x] 8.3 [backend] Add the optional rerankers `cross_encoder` and `litellm` under `retrieval.vector.reranker`, off by default. Verify: unit tests for order, a missing score, one use of the local model at a time and the time limit.

## 8a. Similarity and search mode

- [x] 8a.1 [backend] Take the keyword field of a Milvus collection from its BM25 function. Verify: an integration test on Milvus Lite with a flow without feature mappings, unit tests with a wrong planned name.
- [x] 8a.2 [backend] Keep results in library order. Verify: a service test where the second set has the better score.
- [x] 8a.3 [backend] Run the shared integration test with L2, cosine and inner product in Milvus, cosine, dot, L2 and Manhattan in Weaviate, and L2 in OpenSearch.
- [ ] 8a.4 [backend] Add cosine and inner product in OpenSearch once the `vectordb` operator creates such an index with the names OpenSearch accepts.

## 9. Validation

- [x] 9.1 [backend] `uv run ruff check --fix .`
- [x] 9.2 [backend] `uv run mypy .`
- [x] 9.3 [backend] `uv run pytest tests/unit/core/retrieval tests/unit/api/routes/test_retrieval.py -q`
- [x] 9.4 [backend] `openspec validate add-retrieval-service --strict`
