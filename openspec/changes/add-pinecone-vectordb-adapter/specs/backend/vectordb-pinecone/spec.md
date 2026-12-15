# backend/vectordb-pinecone Specification

## Purpose
The Pinecone provider of the `vectordb` operator. This capability allows docpipe pipelines to stream, chunk, embed, and index document vectors and metadata into Pinecone managed vector databases (serverless and pod-based) via `VectorStorePort`.

## ADDED Requirements

### Requirement: Pinecone provider registration and metadata exposure
The operator SHALL accept `provider: "pinecone"` and route all writes and index operations to the Pinecone index described in `provider_config`. Operator metadata SHALL list `pinecone` among the `provider` valid values and SHALL publish the `provider_config` JSON schema for it without requiring `pinecone` to be installed at metadata inspection time.

#### Scenario: Pinecone listed in operator metadata
- **WHEN** a client queries `VectorDBOperator.get_metadata()`
- **THEN** the `provider` attribute's valid values include `pinecone` alongside `opensearch`, `milvus`, and `weaviate`
- **AND** `provider_config.providers.pinecone` describes Pinecone configuration fields (`index_name`, `api_key`, `namespace`, `cloud`, `region`, `spec_type`, `pod_type`, `metric`, `batch_size`, `timeout`, `index_ready_timeout`)

#### Scenario: Credential fields marked sensitive
- **WHEN** operator metadata is generated
- **THEN** `api_key` under `provider_config.providers.pinecone` is marked as sensitive

### Requirement: Pinecone configuration validation and credential hygiene
The `provider_config` SHALL require `index_name` and `api_key`. Validation SHALL reject missing or invalid parameters before connecting to Pinecone, with error messages naming the offending field without leaking secret values or environment variables. Offline flow validation SHALL defer connecting when credentials contain Vault placeholder sentinels.

#### Scenario: Missing required index_name or api_key
- **WHEN** `provider_config` omits `index_name` or `api_key`
- **THEN** operator validation appends descriptive error messages without establishing network connections

#### Scenario: Secret reference resolution
- **WHEN** `api_key` is configured with an environment variable reference (`$PINECONE_API_KEY` or `${PINECONE_API_KEY}`)
- **THEN** the reference is resolved at connection time and never logged or exposed in error messages

#### Scenario: Flow validation credential placeholder deferral
- **WHEN** flow validation runs with a Vault credential placeholder (`__vault_placeholder__`) or validation secret sentinel
- **THEN** the adapter defers client initialization and skips network connection attempts

#### Scenario: Non-applicable feature warnings
- **WHEN** `allowed_users` or `schema_template_path` is configured
- **THEN** `allowed_users` mapping is dropped and a warning notification is emitted indicating that ACL and schema templates are not supported on Pinecone

### Requirement: Pinecone index lifecycle, readiness polling, and schema validation
The operator SHALL automatically verify index existence, create serverless or pod indexes when absent, poll for asynchronous index readiness before allowing operations, and validate existing index dimensions and metrics against the runtime pipeline configuration.

#### Scenario: Index creation for missing serverless index with readiness polling
- **WHEN** the target Pinecone index does not exist and `spec_type="serverless"`
- **THEN** the adapter creates a serverless index using the detected vector dimension, configured metric, and `ServerlessSpec(cloud=cloud, region=region)`
- **AND** polls `describe_index` until index status is `Ready` (or raises a timeout error if readiness is not achieved within `index_ready_timeout`)

#### Scenario: Existing index dimension mismatch
- **WHEN** the target index already exists but its dimension differs from the runtime embeddings dimension
- **THEN** schema validation raises an error reporting the dimension mismatch and aborts execution before writing

### Requirement: Pinecone batch document upsert and strict metadata formatting
The adapter SHALL format document chunks into valid Pinecone vector objects with strict metadata typing (`str`, `int`, `float`, `bool`, or `list[str]`), strip `None` values, serialize nested objects to JSON strings, batch them according to `batch_size`, and upsert them to the configured namespace.

#### Scenario: Batch document indexing
- **WHEN** a table with chunked embeddings and document metadata is transformed
- **THEN** chunks are formatted into positional primary keys (`{sha3_512(file_id)}_chunk_{chunk_index}` generated via `generate_positional_pk`), dense vectors, and strictly typed metadata, then upserted via `index.upsert()` into the target namespace

#### Scenario: Nested metadata serialization
- **WHEN** chunk metadata contains nested dictionaries or non-primitive attributes
- **THEN** nested structures are serialized to JSON strings and `None` fields are stripped to ensure Pinecone API compliance

#### Scenario: Error attribution on upsert failure
- **WHEN** an upsert operation fails for a batch of vectors
- **THEN** failed chunks are mapped to their parent document IDs in the execution metadata and the failed documents count is updated

### Requirement: Stale chunk cleanup and document deletion
The adapter SHALL support retrieving existing chunk IDs for processed document IDs using key prefix listing or metadata filtering, and deleting stale chunks or explicitly deleted documents from the index.

#### Scenario: Stale chunk deletion
- **WHEN** a document with an existing document ID is re-indexed with new chunks
- **THEN** previously indexed chunk IDs (matching prefix `{sha3_512(doc_id)}_chunk_`) for that document ID that are absent from the new chunk set are deleted from Pinecone
