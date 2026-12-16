# backend/vectordb-pinecone Specification

## Purpose
The Pinecone provider of the `vectordb` operator. This capability allows docpipe pipelines to stream, chunk, embed, and index document vectors and metadata into Pinecone managed vector databases (serverless and pod-based) via `VectorStorePort`.

## ADDED Requirements

### Requirement: Pinecone provider registration and metadata exposure
The operator SHALL accept `provider: "pinecone"` and route all writes and index operations to the Pinecone index described in `provider_config`. Operator metadata SHALL list `pinecone` among the `provider` valid values and SHALL publish the `provider_config` JSON schema for it without requiring `pinecone` to be installed at metadata inspection time.

#### Scenario: Pinecone listed in operator metadata
- **WHEN** a client queries `VectorDBOperator.get_metadata()`
- **THEN** the `provider` attribute's valid values include `pinecone` alongside `opensearch`, `milvus`, and `weaviate`
- **AND** `provider_config.providers.pinecone` describes every `PineconeConfig` field: `index_name`, `api_key`, `namespace`, `host`, `cloud`, `region`, `spec_type`, `environment`, `pod_type`, `replicas`, `pods`, `metric`, `batch_size`, `timeout`, `index_ready_timeout`

#### Scenario: Credential fields marked sensitive
- **WHEN** operator metadata is generated
- **THEN** `api_key` under `provider_config.providers.pinecone` is marked as sensitive

### Requirement: Pinecone configuration validation and credential hygiene
The `provider_config` SHALL require `index_name` and `api_key`. Validation SHALL reject missing or invalid parameters before connecting to Pinecone, with error messages naming the offending field without leaking secret values or environment variables. Offline flow validation SHALL defer connecting when credentials contain Vault placeholder sentinels.

#### Scenario: Missing required index_name or api_key
- **WHEN** `provider_config` omits `index_name` or `api_key`
- **THEN** operator validation appends descriptive error messages without establishing network connections

#### Scenario: Invalid index_name format
- **WHEN** `index_name` contains characters outside lowercase letters, digits, and hyphens (`^[a-z0-9-]+$`), or is longer than 45 characters
- **THEN** validation fails with an error naming `index_name` before any network connection is made

#### Scenario: Pod spec requires environment and pod_type
- **WHEN** `spec_type` is `pod`, `host` is not set, and `environment` or `pod_type` is missing
- **THEN** validation fails with an error naming each missing field before any network connection is made

#### Scenario: Serverless-only and pod-only fields do not cross-validate
- **WHEN** `spec_type` is `serverless` and pod-only fields (`environment`, `pod_type`, `replicas`, `pods`) are set, or `spec_type` is `pod` and `cloud` or `region` are set
- **THEN** the fields that do not apply to the selected `spec_type` are ignored and do not cause a validation error

#### Scenario: Insecure host rejected
- **WHEN** `host` is set to an `http://` URL
- **THEN** validation fails with an error naming `host` and stating that an encrypted `https://` connection is required

#### Scenario: Secret reference resolution
- **WHEN** `api_key` is configured with an environment variable reference (`$PINECONE_API_KEY` or `${PINECONE_API_KEY}`)
- **THEN** the reference is resolved at connection time and never logged or exposed in error messages

#### Scenario: Secret redaction in errors
- **WHEN** a Pinecone SDK call fails with an exception whose text contains the resolved API key
- **THEN** logs and the raised `DocpipeException` message contain the redacted form, produced by a `redact_secrets` helper defined in the Pinecone adapter package

#### Scenario: Flow validation credential placeholder deferral
- **WHEN** flow validation runs with a Vault credential placeholder (`__vault_placeholder__`) or validation secret sentinel
- **THEN** the adapter defers client initialization and skips network connection attempts

#### Scenario: Non-applicable feature warnings
- **WHEN** `allowed_users` or `schema_template_path` is configured
- **THEN** `allowed_users` mapping is dropped and a warning notification is emitted indicating that ACL and schema templates are not supported on Pinecone

### Requirement: Unsupported upstream vector modes are rejected
The adapter writes exactly one dense vector per chunk. It SHALL reject binary vectors, sparse vector mode, and more than one dense vector column with a `DocpipeException` (`status_code=400`, `error_code=OPERATOR_CONFIGURATION_INVALID`) whose message names the unsupported setting, at flow validation time where the information is available and again before any write for runs that skip validation.

#### Scenario: Binary vector feature rejected at flow validation
- **WHEN** a flow is validated and an upstream feature has type `vector_binary` (for example from `EmbeddingsOperator` with `quantization` of `binary` or `ubinary`)
- **THEN** `validate_vector_feature_types()` raises an invalid-configuration error stating that binary vector features are not supported by Pinecone, before any index is created

#### Scenario: Sparse vector mode rejected
- **WHEN** `add_sparse_vector` is `true` for a Pinecone node
- **THEN** operator validation reports an error stating that sparse vectors are not supported by Pinecone, and index creation or schema validation raises the same invalid-configuration error if validation was skipped
- **AND** the flag is not silently ignored, so a sparse-only flow never reaches runtime with no vector to write

#### Scenario: Multiple dense vector columns rejected
- **WHEN** more than one available feature has `type="vector"` and is available for the vector database
- **THEN** operator validation reports a configuration error listing the dense vector columns found and stating that exactly one is supported, and index creation or schema validation raises the same error if validation was skipped

### Requirement: Pinecone index lifecycle, readiness polling, and schema validation
The operator SHALL automatically verify index existence, create serverless or pod indexes when absent, poll for asynchronous index readiness before allowing operations, and validate existing index dimensions and metrics against the runtime pipeline configuration.

#### Scenario: Index creation for missing serverless index with readiness polling
- **WHEN** the target Pinecone index does not exist and `spec_type="serverless"`
- **THEN** the adapter creates a serverless index using the detected vector dimension, configured metric, and `ServerlessSpec(cloud=cloud, region=region)`
- **AND** polls `describe_index` until index status is `Ready` (or raises a timeout error if readiness is not achieved within `index_ready_timeout`)

#### Scenario: Index creation for missing pod index
- **WHEN** the target Pinecone index does not exist and `spec_type="pod"`
- **THEN** the adapter creates the index using the detected vector dimension, configured metric, and `PodSpec(environment=environment, pod_type=pod_type, pods=pods, replicas=replicas)`, then polls for readiness as for serverless indexes

#### Scenario: Existing index dimension mismatch
- **WHEN** the target index already exists but its dimension differs from the runtime embeddings dimension
- **THEN** schema validation raises an error reporting the dimension mismatch and aborts execution before writing

#### Scenario: Direct host bypasses control-plane calls
- **WHEN** `host` is configured
- **THEN** the adapter opens the data-plane handle with `pc.Index(host=host)`, does not call `has_index`, `create_index`, or `describe_index`, treats the index as existing, and never creates it
- **AND** validates the detected dimension against `describe_index_stats().dimension`, raising the same dimension-mismatch error on a mismatch
- **AND** emits a warning that the metric could not be validated through the data plane

### Requirement: Pinecone batch document upsert and strict metadata formatting
The adapter SHALL format document chunks into valid Pinecone vector objects with strict metadata typing (`str`, `int`, `float`, `bool`, or `list[str]`), strip `None` values, serialize nested objects to JSON strings, batch them according to `batch_size` and the Pinecone request size limit, and upsert them to the configured namespace.

#### Scenario: Batch document indexing
- **WHEN** a table with chunked embeddings and document metadata is transformed
- **THEN** chunks are formatted into positional primary keys (`{sha3_512(file_id)}_chunk_{chunk_index}` generated via `generate_positional_pk`), dense vectors, and strictly typed metadata, then upserted via `index.upsert()` into the target namespace

#### Scenario: Nested metadata serialization
- **WHEN** chunk metadata contains nested dictionaries or non-primitive attributes
- **THEN** nested structures are serialized to JSON strings and `None` fields are stripped to ensure Pinecone API compliance

#### Scenario: Metadata over the per-vector limit rejects only that chunk
- **WHEN** the serialized metadata of a chunk exceeds 40 KB (40,960 bytes, measured in UTF-8 bytes)
- **THEN** that chunk is rejected before any upsert request is built and recorded in `failed_items` with a reason naming its size and the limit, its parent document is counted as failed, and the other chunks of the batch are still upserted
- **AND** the metadata is not truncated

#### Scenario: Batches respect the 2 MB request limit
- **WHEN** the prepared vectors of a batch would exceed the Pinecone upsert request size limit before `batch_size` vectors are collected
- **THEN** the batch is split so that every upsert request stays below the size limit as well as `batch_size` vectors

#### Scenario: Error attribution on upsert failure
- **WHEN** an upsert operation fails for a batch of vectors
- **THEN** failed chunks are mapped to their parent document IDs in the execution metadata and the failed documents count is updated

### Requirement: Stale chunk cleanup and document deletion
The adapter SHALL support retrieving existing chunk IDs for the processed file IDs (values of the mapped `id` feature, as passed by `VectorDBOperator`, not `doc_id_hash`) and deleting stale chunks or explicitly deleted documents from the index. Lookup SHALL use key-prefix listing on serverless indexes and a metadata-filter query on pod indexes, since ID listing is not supported on pod indexes.

#### Scenario: Stale chunk deletion
- **WHEN** a document with an existing file ID is re-indexed with new chunks
- **THEN** previously indexed chunk IDs (matching prefix `{sha3_512(file_id)}_chunk_`) for that file ID that are absent from the new chunk set are deleted from Pinecone

#### Scenario: Stale chunk lookup on a serverless index
- **WHEN** `get_chunk_ids_for_documents` is called for a serverless index
- **THEN** chunk IDs are retrieved with `index.list(prefix=...)` in the configured namespace and returned grouped by file ID

#### Scenario: Stale chunk lookup on a pod index
- **WHEN** `get_chunk_ids_for_documents` is called for a pod index
- **THEN** `index.list` is not used; chunk IDs are retrieved with `index.query` using a non-zero dummy vector of the index dimension, `top_k` of 10,000, and a metadata filter on the column mapped from the `id` feature, and returned grouped by file ID
- **AND** a warning is logged when a query returns 10,000 matches, because results may be truncated

#### Scenario: Custom id feature mapping
- **WHEN** the `id` feature is mapped to a column other than `document_id` through `feature_mappings`
- **THEN** the pod-index metadata filter uses that mapped column, never `doc_id_hash`

#### Scenario: Pod index without id mapping
- **WHEN** `spec_type` is `pod` and no `id` feature mapping exists
- **THEN** operator validation reports an error stating that an `id` mapping is required for stale chunk lookup on pod indexes

#### Scenario: Chunk deletion in batches
- **WHEN** `delete_documents_by_ids` is called with more than 500 chunk IDs
- **THEN** deletions are issued in batches of at most 500 IDs in the configured namespace and the returned tuple reports successful and failed counts

### Requirement: Pinecone document queries and counts
The adapter SHALL implement document-name queries and document counts scoped to the configured namespace, within Pinecone's query limits.

#### Scenario: Query by document names
- **WHEN** `query_by_doc_names` is called
- **THEN** the adapter issues metadata-filter queries with a non-zero dummy vector, `top_k` of 10,000, and a filter on the column mapped from the `name` feature, and projects results to the requested fields
- **AND** a warning is logged when a query returns 10,000 matches, because results may be truncated

#### Scenario: Document count is namespace-scoped
- **WHEN** `get_document_count` is called and the index contains vectors in several namespaces
- **THEN** the count equals `vector_count` of the configured namespace from `describe_index_stats()`, not `total_vector_count`
- **AND** `0` is returned when the configured namespace has no entry

### Requirement: Pinecone flow enrichment and resource metadata
`PineconeResourceMetadata` SHALL provide read-only live index discovery and schema introspection for flow enrichment, using the same normalized result shape as the other adapters, and SHALL be routed by `VectorDBMetadataFetcher`.

#### Scenario: Live indexes discovered during enrichment
- **WHEN** flow enrichment is requested for a Pinecone node with a valid `api_key`
- **THEN** existing index names from `list_indexes()` are returned in `available_resources`

#### Scenario: Selected index schema and normalized stored metadata
- **WHEN** an existing index is selected in `provider_config`
- **THEN** `selected_resource_schema` reports the index dimension, metric, and property types
- **AND** `stored_resource_metadata` reports `vector_similarity` (`cosine`, `dotproduct`, or `euclidean`), `dimension_size`, and `index_type` set to `null`, because Pinecone has no selectable index algorithm
- **AND** `is_docpipe_supported_resource` reports `supported: True` with `collection_name` set to the index name

#### Scenario: Sparse features are not mappable
- **WHEN** `project_mappable_features` is called with upstream features that include a feature of type `vector_sparse`
- **THEN** the returned projection omits that feature, performs no I/O or credential resolution, and leaves the input `available_features` unmodified

#### Scenario: Unreachable Pinecone during enrichment
- **WHEN** Pinecone is unreachable or authentication fails during enrichment
- **THEN** an empty fallback metadata structure is returned without raising and without leaking the API key

#### Scenario: Blank or unconfigured provider_config
- **WHEN** a Pinecone node has an absent, empty-object, null, or blank-string `provider_config`, or one missing `index_name` or `api_key`
- **THEN** enrichment succeeds without opening a connection and omits live resource metadata, while mappable features remain projected and `input_features` retains the upstream feature set
