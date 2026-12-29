# Spec Delta

## Purpose

How a question is answered from vector stores: which stores are searched for a document set or library, how each store's cluster connection is found, how the question is embedded, how stores are searched and reranked, when an answer is synthesized, how access-controlled document sets are handled, and how results are cached. Stores are chosen only from the data card of each document set (`backend/derivative-resolution`) and the deployer's configuration. The HTTP contract is `backend/retrieval-api`.

## ADDED Requirements

### Requirement: Routing comes from the data card
The engine SHALL take the vector stores of each target document set from the derivative resolver, and SHALL NOT read `DocumentSet.metadata`, classify intent, or call an LLM to choose stores. A library query SHALL cover the library's document sets.

#### Scenario: Set with a resolved store
- **WHEN** the resolver returns one vector store with an embedding model for a document set
- **THEN** that store is searched and no other vector store is

#### Scenario: Set with no store
- **WHEN** the resolver returns no vector stores for a document set
- **THEN** nothing is searched for it and `additional_info` has the note `no_vector_store`

#### Scenario: Metadata is ignored
- **WHEN** a document set's `metadata` holds keys named `retrieval_derivatives` or `acl_protected`
- **THEN** routing and ACL handling are the same as without them

### Requirement: Stores that cannot be routed are skipped with a generic note
The engine SHALL skip a store, record one generic note code, and mark the response `partial` when its embedding is missing, has no `model_id`, a set type other than `dense`, or a model that is not allowed, and when its provider has no adapter or its connection is not configured. A null `embedding_type` SHALL remain routable. Notes SHALL NOT contain store, host, path, or model names.

#### Scenario: No embedding model
- **WHEN** a resolved store has a null embedding
- **THEN** it is not searched and the note `no_embedding_model` is recorded

#### Scenario: Vector size not recorded
- **WHEN** a resolved store has an embedding with a model and a null `dimension_size`, for example after a run that stored no new vectors
- **THEN** it is searched, because the search does not use the recorded size

#### Scenario: Binary embedding type
- **WHEN** a resolved store has an embedding with `embedding_type` `binary`
- **THEN** it is not searched, no query vector is built for it, and the note `embedding_type_unsupported` is recorded

#### Scenario: Embedding type not recorded
- **WHEN** a resolved store has an embedding with a null `embedding_type` and a model and dimension
- **THEN** it is routed as a dense store

#### Scenario: Embedding model not allowed
- **WHEN** a resolved store names an embedding `(provider, model_id)` that is not in `retrieval.embeddings.allowed_models`
- **THEN** it is not searched, no embedding call is made for it, and the note `embedding_model_not_allowed` is recorded without the model name

#### Scenario: Provider without an allowlist entry
- **WHEN** `allowed_models` has no entry for the store's embedding provider
- **THEN** the store is skipped with `embedding_model_not_allowed`

#### Scenario: Wildcard entry
- **WHEN** `allowed_models` lists `"*"` for the provider
- **THEN** any `model_id` of that provider is routable

#### Scenario: Unsupported provider
- **WHEN** a resolved store names a provider for which no adapter is registered
- **THEN** it is not searched and the note `provider_unsupported` is recorded

#### Scenario: Cross-flow conflict
- **WHEN** the resolver reports an embedding conflict for a store
- **THEN** the newest value is used and the note `embedding_conflict` is recorded

### Requirement: Index fields come from the column mapping
The engine SHALL use the store's `column_mapping` for the id, text, vector, and sparse field names. A null entry SHALL use the `vectordb` operator default (`document_id`, `text`, `vector_embeddings`, `sparse_embeddings`), except `allowed_users`, which has no default. It SHALL NOT use the embedding's source `feature` as an index field. A sparse field SHALL be used only when the store's `add_sparse_vector` is true.

#### Scenario: Mapped vector column
- **WHEN** `column_mapping.vector` is `vec_v2` while the card records the feature `embeddings`
- **THEN** the search targets `vec_v2`

#### Scenario: Null mapping uses defaults
- **WHEN** `column_mapping.vector` and `column_mapping.text` are null
- **THEN** the search targets `vector_embeddings` and `text`

#### Scenario: Sparse field with another name in Milvus
- **WHEN** the BM25 function of a Milvus collection writes the words of the text field to another field than the planned one
- **THEN** the hybrid search uses the field of that function

#### Scenario: Unknown sparse mode
- **WHEN** `add_sparse_vector` is null
- **THEN** the search is dense only

### Requirement: Named connections
The engine SHALL find a store's cluster from `retrieval.vector_stores.<provider>.<connection>`. A block of mappings SHALL be named connections, and a block with any non-mapping value SHALL be one connection named `default`. A mixed block, or a name not matching `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, SHALL be invalid. A null card `connection` SHALL use `default`. A named connection that is not configured SHALL be unroutable and SHALL NOT use `default`.

#### Scenario: Flat block is the default
- **WHEN** `retrieval.vector_stores.opensearch` holds `host` and `port` and the card records no connection
- **THEN** the store is searched using that block

#### Scenario: Named connection
- **WHEN** the card records connection `opensearch-eu` and `retrieval.vector_stores.opensearch` has a mapping named `opensearch-eu`
- **THEN** the store is searched using that mapping

#### Scenario: Unmapped connection never falls back
- **WHEN** the card records connection `opensearch-eu`, no such connection is configured, and a `default` connection is configured
- **THEN** the store is not searched and the note `connection_not_configured` is recorded

#### Scenario: Mixed block is invalid
- **WHEN** a provider block contains both a scalar value and a nested mapping
- **THEN** retrieval stays disabled and `/v2/retrieval/readyz` returns `503`

#### Scenario: Invalid connection name
- **WHEN** a nested provider block has a key such as `eu cluster` or `https://host`
- **THEN** retrieval stays disabled and `/v2/retrieval/readyz` returns `503`

### Requirement: Placeholders in connection settings
A connection value that is exactly `${NAME}` (`NAME` matching `[A-Za-z_][A-Za-z0-9_]*`) SHALL be replaced once at startup by that environment variable. Every other form (`$NAME`, `${NAME:-default}`, an upper-case literal such as `MY_PASS`, a placeholder inside a longer string) SHALL stay literal. An unset variable SHALL make only its own connection unusable, as if not configured, and SHALL NOT affect any other connection.

#### Scenario: Placeholder resolved
- **WHEN** a connection value is `${OS_PASSWORD}` and the variable is set
- **THEN** the connection uses the variable's value

#### Scenario: Unresolved variable
- **WHEN** a connection value is `${VAR}` and the variable is not set
- **THEN** that connection is treated as not configured

#### Scenario: Other connections are unaffected
- **WHEN** connection `a` has an unresolved placeholder and connection `b` has none
- **THEN** `b` is searched normally and `a` is reported as `connection_not_configured`

#### Scenario: Literal that starts with a dollar sign
- **WHEN** a password value is `$ecret` or `MY_PASS`, and an environment variable of that name is set
- **THEN** the value is used as written and nothing is expanded

### Requirement: Connection settings stay private
The engine SHALL NOT log, return, cache-key, or put in telemetry any connection setting, credential, host, or driver error text. It SHALL NOT log the question or the document text sent to a model.

#### Scenario: Driver error
- **WHEN** a store search fails with a driver error that contains a host and a password
- **THEN** neither appears in the response, the logs, or telemetry attributes

### Requirement: Query embedding
The engine SHALL embed the query with the embedding provider and `model_id` recorded for each store, and SHALL embed once per distinct provider and model among the targets. A null embedding provider SHALL use `retrieval.embeddings.default_provider`. A failed embedding SHALL fail only the stores that need that model.

#### Scenario: Shared model
- **WHEN** ten stores use the same embedding model
- **THEN** the query is embedded once

#### Scenario: Provider falls back to config
- **WHEN** a store's embedding provider is null
- **THEN** the query is embedded with the configured default provider and the recorded `model_id`

#### Scenario: Embedding failure is contained
- **WHEN** embedding with one model fails and another store uses a different model
- **THEN** the other store is searched and the response is `partial`

### Requirement: Concurrent bounded search
The engine SHALL search stores concurrently, at most `retrieval.max_concurrent_searches` at a time, and SHALL give each store search at most `retrieval.search_timeout_seconds`. A failing or timed-out store SHALL add the note `store_failed` and SHALL NOT fail the others. A library query SHALL cover at most `retrieval.max_document_sets` document sets in the library's order, and a larger library SHALL record the note `document_set_limit`.

#### Scenario: One store times out
- **WHEN** one of three stores exceeds the per-store timeout
- **THEN** the other two return results and the response is `partial` with the note `store_failed`

#### Scenario: Timed-out call still running
- **WHEN** `max_concurrent_searches` is 1 and a store call goes on after its timeout
- **THEN** the next store is searched only after that call has ended

#### Scenario: Large library
- **WHEN** a library has 30 document sets and `max_document_sets` is 20
- **THEN** the first 20 are searched and the note `document_set_limit` is recorded

#### Scenario: Result order
- **WHEN** several stores return hits
- **THEN** there is one result per store with hits, hits are never interleaved across stores, and results are in library order

### Requirement: Order of results from several stores
Results of vector stores SHALL be in the order of the document sets in the library. The engine SHALL NOT order or merge them by score, because every store scores in its own way and a hybrid score only ranks hits inside its store.

#### Scenario: Better score in a later set
- **WHEN** the second document set of a library has a hit with a higher score than every hit of the first
- **THEN** the result of the first set still comes first

### Requirement: Higher scores are better
Within one result, a hit with a higher `score` SHALL be the better one for every similarity the `vectordb` operator can create for dense vectors. An adapter SHALL NOT send the card's `similarity` to the store, because the operator accepts an existing index with another one.

#### Scenario: Distance and similarity
- **WHEN** an index uses `l2` or `manhattan`, where smaller is closer, or `inner_product` or `cosine`, where larger is closer
- **THEN** the closest chunk has the highest score in each of them

#### Scenario: Card and index disagree
- **WHEN** the card records `cosine` and the index was created with `l2`
- **THEN** the search succeeds and ranks by `l2`

### Requirement: Dense and hybrid search by provider
The engine SHALL search each store through the adapter registered for its provider. A store with a sparse field SHALL be searched with a hybrid dense and sparse query, and a hybrid failure on a provider with a dense fallback SHALL fall back to dense only. To query a provider added later, the engine SHALL need only an adapter, which declares whether it filters by user, and a registration.

#### Scenario: Hybrid with fallback
- **WHEN** a Milvus store has a sparse field and the hybrid query fails
- **THEN** the store is searched dense only and its hits are returned

#### Scenario: New provider
- **WHEN** an adapter is registered for a new provider name
- **THEN** stores of that provider are searched without any other change

### Requirement: More sections of the best documents
After a store returns hits, the engine SHALL search the same store once more, only inside the documents of its best hits: at most `retrieval.vector.focus_documents` documents, in the order of their best hit. It SHALL append at most `retrieval.vector.focus_sections` hits that are not in the first result, after the first ones. It SHALL use the same access filter as the first search and the time that search left. `focus_documents` 0 SHALL turn it off.

#### Scenario: Answer in another section
- **WHEN** a document is among the best hits, but its section with the answer is not among the first `limit` hits
- **THEN** that section is searched for inside the document and appended to the hits

#### Scenario: Protected set
- **WHEN** the set is protected and a chunk of a found document does not list the caller
- **THEN** the second search does not return that chunk

#### Scenario: Second search fails
- **WHEN** the second search fails or takes too long
- **THEN** the first hits are returned and the store does not count as failed

#### Scenario: Hits without a document ID
- **WHEN** no hit has a document ID
- **THEN** there is no second search

### Requirement: Optional reranking
When a reranker is configured, the engine SHALL fetch `max(limit, rerank_candidates)` hits from a store, rerank them, and return at most `limit`. On a reranker error or timeout it SHALL return the first `limit` hits in their original order. With none configured, hits SHALL be returned in store order truncated to `limit`. The same SHALL apply to the second search with its own limit.

#### Scenario: Off by default
- **WHEN** `retrieval.vector.reranker` is not set
- **THEN** no reranking model is loaded or called

#### Scenario: Scores
- **WHEN** hits were reranked
- **THEN** their `score` is the score of the reranking model

#### Scenario: Reranker error
- **WHEN** the reranker fails
- **THEN** the original order truncated to `limit` is returned

### Requirement: Optional answer synthesis
When an inference LLM is configured and at least one hit has text, the engine SHALL populate `generated_text` from the hits that have text, up to `retrieval.synthesis.max_context_characters` of text. The hits SHALL always be returned. A synthesis failure SHALL leave `generated_text` null and mark the response `partial`. With no LLM configured or no hit with text, `generated_text` SHALL be null and no LLM call SHALL be made.

#### Scenario: Answer from hits
- **WHEN** an LLM is configured and a search returns hits
- **THEN** `generated_text` is populated and the hits are in `results`

#### Scenario: Hits without text
- **WHEN** an LLM is configured and every hit has null `text`
- **THEN** the hits are returned, no LLM call is made, `generated_text` is null, and the response is not marked `partial` for that reason

#### Scenario: Mixed hits
- **WHEN** some hits have text and some do not
- **THEN** only hits with text are used in the synthesis context and all hits are returned

#### Scenario: Several stores
- **WHEN** a search returns more hits from one store than fit into the context, and hits from a second store
- **THEN** the context holds hits from both stores

#### Scenario: Very long section
- **WHEN** a hit holds more text than the context allows
- **THEN** its text is cut, and the context still holds text of the other stores

#### Scenario: No LLM
- **WHEN** no LLM is configured
- **THEN** `generated_text` is null and the hits are returned

#### Scenario: Synthesis failure
- **WHEN** the LLM call fails
- **THEN** the hits are returned, `generated_text` is null, and the response is `partial`

### Requirement: Context by document
The synthesis context SHALL group the sections of a document under the document's name, in the order they were found, and SHALL hold each section of a document once. A hit without a document ID SHALL stand alone, and an ID of a store that is not correlatable SHALL count only inside that store. The model SHALL be told that sections and documents can be missing.

#### Scenario: Two sections of one document
- **WHEN** two hits come from the same document
- **THEN** the context has one entry with the document's name and both sections

#### Scenario: One document refers to another
- **WHEN** an invoice names a contract by its document name and sections of both were found
- **THEN** the context shows which sections belong to that contract

### Requirement: Fail-closed handling of access-controlled document sets
A document set SHALL be treated as ACL-protected whenever the resolver reports `acl_protected` true, that is, unless its data card records `propagate_source_acls` false. A set with no card, or whose card holds a null `propagate_source_acls`, is therefore protected.

#### Scenario: Unprotected set
- **WHEN** the card records `propagate_source_acls` false
- **THEN** its stores are searched without an ACL filter

#### Scenario: No recorded run
- **WHEN** a set has no data card run
- **THEN** it is treated as protected

#### Scenario: Store shared by two sets
- **WHEN** two sets name the same store (same provider, connection, and path), one is protected, and the other is not
- **THEN** a search on the unprotected set carries no ACL filter, because the engine does not track which sets share a store; a protected derivative must belong to one set only, or every set that shares it must have ACL enabled

### Requirement: Protected sets are searched only through filterable stores
For a protected set the engine SHALL search a store only when its provider can filter by `allowed_users` and the store's `allowed_users` column is known, and it SHALL apply the filter for the caller. The filter SHALL compare whole user names, and a store whose field cannot do that SHALL NOT be searched. Any other store of a protected set SHALL be skipped with the note `acl_protected_store_skipped`.

#### Scenario: Protected set on a filterable provider
- **WHEN** a protected set has an OpenSearch store with a known `allowed_users` column
- **THEN** the search carries the `allowed_users` filter for the caller

#### Scenario: Caller's name is part of a listed name
- **WHEN** a chunk lists only `bob@example.com` and the caller is `bob`
- **THEN** the chunk is not returned

#### Scenario: Filter column unknown
- **WHEN** a protected set has an OpenSearch store and `column_mapping.allowed_users` is null
- **THEN** the store is skipped with `acl_protected_store_skipped`

#### Scenario: Protected set on a provider without filtering
- **WHEN** a protected set has a Milvus or Weaviate store
- **THEN** the store is skipped with `acl_protected_store_skipped`

#### Scenario: Authentication disabled
- **WHEN** authentication is disabled and a protected OpenSearch store is searched
- **THEN** the reserved local principal matches no `allowed_users` entry and the store returns no hits

#### Scenario: New provider defaults to skipped
- **WHEN** a provider adapter does not declare ACL filtering
- **THEN** its stores are skipped for protected sets

### Requirement: Result cache
When caching is enabled and `disable_cache` is not true, the engine SHALL return a cached `success` response for an identical request from the same caller. The cache key SHALL include the caller, the normalized request, and each target document set's ACL state and `updated_at`. `disable_cache` SHALL skip both lookup and write. A `partial` or `error` response SHALL NOT be cached. Entries SHALL NOT be shared between callers.

#### Scenario: Cache hit
- **WHEN** the same caller repeats a request within the TTL and no target set changed
- **THEN** the cached response is returned without searching any store

#### Scenario: Re-ingest invalidates
- **WHEN** a target document set's `updated_at` or ACL state changes
- **THEN** the next identical request searches the stores again

#### Scenario: Other caller
- **WHEN** a different user sends the same request
- **THEN** it does not receive the first user's cached response

#### Scenario: Bypass
- **WHEN** `disable_cache` is true
- **THEN** stores are searched and the cache is neither read nor written

### Requirement: Telemetry carries no sensitive data
Each search SHALL produce an active trace span and, when metrics are enabled, count and latency metrics. Span and metric attributes SHALL hold only counts, status, and generic codes, and SHALL NOT contain query text, user names, store names, or connection details. Exceptions recorded on spans SHALL be sanitized. No new endpoint SHALL be added.

#### Scenario: Span attributes
- **WHEN** a search runs with telemetry enabled
- **THEN** the span has counts and a status, does not have the query text or a store name, and any error message is scrubbed
