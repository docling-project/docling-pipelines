# backend/vectordb-operator Specification

## Purpose
The VectorDB operator ingests vectorized chunk embeddings and document metadata from PyArrow tables into supported vector database backends (OpenSearch, Milvus). It supports dense, sparse, and hybrid vector indexing, automatic embedding dimension detection, index/collection lifecycle management, schema validation, stale chunk cleanup, flow enrichment resource introspection, and detailed execution failure metrics.

## Requirements

### Requirement: Operator table and metadata contract
The VectorDB operator SHALL accept a PyArrow table containing a document ID/hash column, chunked text, and vector embedding columns. It SHALL return the input table with execution metadata reporting processed documents, failed document details, indexed chunk counts, and node execution status.

#### Scenario: Successful table transform
- **WHEN** a valid PyArrow table with document IDs, chunks, and embeddings is transformed
- **THEN** the operator indexes the documents into the configured vector store and returns the table with `status="SUCCEEDED"` and `processed_docs` count matching unique input document IDs

#### Scenario: Empty input table
- **WHEN** an empty PyArrow table is provided to the operator
- **THEN** the operator returns the empty table immediately with zero processed documents without issuing database index requests

#### Scenario: Missing required document ID column
- **WHEN** the input table lacks the configured document ID/hash column
- **THEN** the operator logs an error, marks node status as `FAILED`, and returns the table without indexing

### Requirement: Vector dimension auto-detection
The operator SHALL inspect configured vector features in `available_features` and automatically detect vector dimensions from in-memory arrays or memory-mapped embedding files for all dense and binary vector columns. For binary vector columns the detected dimension SHALL be the number of bits (`len(bytes) * 8`), and rows holding empty byte strings SHALL be skipped.

#### Scenario: Dense embeddings dimension detection
- **WHEN** one or more dense embedding columns are present in `available_features`
- **THEN** the operator detects dimensions for each column and maps them to their respective target vector fields

#### Scenario: Binary embeddings dimension detection
- **WHEN** a binary vector column holds packed-bit `bytes` values (in memory or in a memory-mapped embedding file)
- **THEN** the detected dimension is the byte length of the first non-empty value multiplied by 8

#### Scenario: Empty byte strings are skipped
- **WHEN** the first rows of a binary vector column hold empty `bytes` values (for example chunks without an embedding)
- **THEN** dimension detection uses the first non-empty value instead of reporting a dimension of 0

#### Scenario: Dimension detection failure
- **WHEN** vector dimensions cannot be determined from the table or embedding metadata
- **THEN** the transform fails with node status `FAILED` and records failures for all input documents

### Requirement: Sparse and hybrid vector indexing
The operator SHALL support pure dense vectors, pure sparse vectors (BM25), pure binary vectors, dual dense-sparse hybrid vector configurations via `add_sparse_vector`, and multi-vector configurations combining dense and binary vectors.

#### Scenario: Pure sparse vector mode
- **WHEN** `add_sparse_vector` is enabled and no dense vector columns are configured
- **THEN** the operator creates sparse vector fields and indexes documents without requiring dense embeddings

#### Scenario: Hybrid dense and sparse vector mode
- **WHEN** `add_sparse_vector` is enabled and dense vector columns are configured
- **THEN** the operator indexes both dense vector embeddings and sparse text representations into the target vector store

#### Scenario: Pure binary vector mode
- **WHEN** a binary vector feature is available for Milvus
- **THEN** the operator creates a `BINARY_VECTOR` field and indexes the byte-packed embeddings using binary indexing algorithms

#### Scenario: Multi-vector hybrid binary and dense mode
- **WHEN** both binary vector and dense float vector features are available for Milvus
- **THEN** the operator creates a collection with both binary and float vector fields and indexes both representations for hybrid and two-stage retrieval

### Requirement: Index and collection lifecycle management
The operator SHALL manage the target vector store index or collection lifecycle automatically during transform, creating the index/collection when absent and validating schema compatibility when present, without exposing a user-configurable `create_index` option. When legacy configurations provide `create_index`, the operator SHALL log a deprecation warning and proceed with automatic index lifecycle handling.

#### Scenario: Index creation when absent
- **WHEN** the target index or collection does not exist at transform time
- **THEN** the operator creates the index or collection with detected vector dimensions and feature mappings before inserting documents

#### Scenario: Schema validation on existing index
- **WHEN** the target index or collection already exists at transform time
- **THEN** the operator validates the existing schema against detected dimensions and feature mappings without recreating the index

#### Scenario: Index creation disabled
- **WHEN** `create_index` is provided in operator configuration
- **THEN** the operator logs a deprecation warning that `create_index` is deprecated and proceeds with automatic index lifecycle handling

#### Scenario: Index creation or schema validation failure
- **WHEN** index creation or schema validation raises an exception
- **THEN** all unique documents in the batch are recorded as failed with the error reason, `processed_docs` is set to 0, and node status is marked `FAILED`

### Requirement: Stale primary key cleanup
The operator SHALL identify existing document primary keys in the vector database for the file IDs being processed and delete stale chunks prior to inserting updated document chunks.

#### Scenario: Re-indexing updated document
- **WHEN** a document with an existing file ID is indexed with new chunks
- **THEN** any preexisting chunks associated with that file ID that are not part of the new chunk set are deleted from the vector database

### Requirement: Batch document indexing and error isolation
The operator SHALL index documents in batches according to configured batch size, aggregating chunk-level failures and associating them with their corresponding parent document IDs.

#### Scenario: Partial chunk indexing failure
- **WHEN** specific chunks fail during bulk indexing
- **THEN** the parent documents of the failed chunks are recorded in metadata as failed documents, and successful documents are recorded in `processed_docs`

### Requirement: Operator metadata and parameter introspection
The operator SHALL expose its configurable parameters, defaults, and data types via `get_metadata()` for API introspection without including `create_index`.

#### Scenario: Operator metadata query
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the metadata response includes parameter definitions for provider, doc ID column, vector dimensions, and sparse vector settings, and excludes `create_index`

### Requirement: Vector store resource metadata and flow enrichment
The vector database adapters SHALL provide live resource introspection for flow enrichment endpoints, retrieving available resources and schema definitions (dense, sparse, and binary vectors), supporting collections with `FLOAT_VECTOR` or `BINARY_VECTOR` fields and tables with `VECTOR` columns, and resolving default feature mappings. Enrichment SHALL tolerate absent, empty, null, or blank provider configuration without opening a connection.

#### Scenario: Live resources discovered during enrichment
- **WHEN** flow feature enrichment is requested for a vectordb node with valid connection configuration
- **THEN** available indices, collections, or tables are fetched from the vector store and returned in `available_resources`

#### Scenario: Selected resource schema and feature mapping resolution
- **WHEN** an existing index, collection, or table name is selected in provider config
- **THEN** its schema is retrieved in `selected_resource_schema` and feature mappings are aligned with the incoming available features

#### Scenario: Binary vector collection schema and metadata inspection
- **WHEN** an existing Milvus collection contains a `BINARY_VECTOR` field
- **THEN** its bit dimension and index metadata (such as `HAMMING` / `JACCARD` metric and binary index type) are extracted into `selected_resource_schema` and `stored_resource_metadata`

#### Scenario: Binary vector collection support check
- **WHEN** an existing Milvus collection contains a `BINARY_VECTOR` field with an index created
- **THEN** `is_docpipe_supported_resource` evaluates to `supported: True` without requiring a `FLOAT_VECTOR` field

#### Scenario: Unreachable vector store during enrichment
- **WHEN** the vector database is unreachable or connection fails during enrichment
- **THEN** an empty fallback metadata structure is returned without raising an unhandled exception or breaking flow enrichment

#### Scenario: Unconfigured provider values
- **WHEN** an OpenSearch, Milvus, Weaviate, or SingleStore node has an absent, empty-object, null, or blank-string `provider_config`
- **THEN** enrichment succeeds without opening a connection and omits live resource metadata from that node
- **AND** provider-specific mappable features remain projected and normalized, while `input_features` retains the upstream feature set

### Requirement: Binary vector field classification and flow validation
The operator SHALL decide whether a vector field is binary only from the type of its feature (`vector_binary` or `vector_type: "binary"`), never from `index_type` or `metric_type`, and flow validation SHALL reject combinations that cannot work before any collection is created.

#### Scenario: Field kind is decided by feature type, not index configuration
- **WHEN** a vector feature has type `vector` and `index_type` is a `BIN_*` index
- **THEN** the field is still created as `FLOAT_VECTOR`; the operator never infers binary from `index_type`, and fails with an invalid-configuration error if the collection has no binary field to use that index

#### Scenario: Flow validation rejects a binary index without a binary vector feature
- **WHEN** a flow is validated and the Milvus `index_type` is a `BIN_*` index while no upstream feature has type `vector_binary`
- **THEN** validation fails with an invalid-configuration error naming the `quantization` setting of the embeddings operator, before any collection is created

#### Scenario: Flow validation rejects binary vector features for OpenSearch
- **WHEN** a flow is validated and an OpenSearch VectorDB node receives an upstream feature of type `vector_binary` (for example from `EmbeddingsOperator` with `quantization` of `binary` or `ubinary`)
- **THEN** validation fails with an invalid-configuration error stating that binary vector features are not supported by OpenSearch, instead of silently creating a `text` field

### Requirement: Binary quantization of embeddings
`EmbeddingsOperator` SHALL support a node-level `quantization` setting (`none`, `binary`, `ubinary`) that converts float embeddings into packed 1-bit vectors and SHALL expose the resulting `embeddings` feature as `vector_binary` with dynamically updated feature descriptions. The setting is read from the embeddings node configuration, not from `global_config`.

#### Scenario: Binary quantization types the embeddings feature
- **WHEN** `EmbeddingsOperator` is configured with `quantization` of `binary` or `ubinary` on its node
- **THEN** feature propagation exposes the embeddings feature as `vector_binary` so downstream VectorDB nodes create a `BINARY_VECTOR` field

#### Scenario: Dynamic feature description based on quantization
- **WHEN** `EmbeddingsOperator` is configured with `quantization` of `binary` or `ubinary`
- **THEN** the `embeddings` feature description is dynamically set to `"Binary vector embeddings for similarity search"`
- **WHEN** `EmbeddingsOperator` is configured with `quantization` of `"none"` or unquantized
- **THEN** the `embeddings` feature description is set to `"Dense vector embeddings for similarity search"`

#### Scenario: Quantized output format
- **WHEN** an embedding of dimension `d` is quantized
- **THEN** the output is a `bytes` value of `ceil(d / 8)` bytes using sign thresholding (`value > 0`) and `numpy.packbits`, and file-backed embeddings record the dimension in bits with dtype `packed_bits`

#### Scenario: Unsupported quantization value
- **WHEN** `quantization` is not one of `none`, `binary` or `ubinary`
- **THEN** the operator raises an invalid-configuration error listing the supported values

### Requirement: Milvus binary index and metric configuration
The Milvus adapter SHALL support binary vector index algorithms (`BIN_FLAT`, `BIN_IVF_FLAT`) and binary similarity metrics (`HAMMING`, `JACCARD`), which are the binary metrics supported by Milvus 2.6.

#### Scenario: Configured BIN_IVF_FLAT index with HAMMING distance
- **WHEN** `index_type="BIN_IVF_FLAT"` and `metric_type="HAMMING"` with custom `nlist` parameters are configured
- **THEN** the Milvus adapter creates the collection index using `BIN_IVF_FLAT` and `HAMMING` metric with the specified parameters

#### Scenario: Configured BIN_FLAT index with JACCARD metric
- **WHEN** `index_type="BIN_FLAT"` and `metric_type="JACCARD"` are configured
- **THEN** the Milvus adapter creates the collection index using exact binary flat scanning and the `JACCARD` similarity metric

#### Scenario: Dense index configured for a collection with a binary field
- **WHEN** `index_type` is a dense index (e.g. `HNSW`) and the collection contains a binary vector field
- **THEN** the dense field uses the configured index, metric and parameters and the binary field is indexed with `BIN_FLAT` and `HAMMING`

#### Scenario: Binary index configured for a mixed collection
- **WHEN** `index_type` is a `BIN_*` index and the collection contains both a binary and a dense vector field
- **THEN** the binary field uses the configured index, binary metric and parameters and the dense field is indexed with `HNSW` and `L2` defaults, and a warning is logged when configured dense settings were replaced

#### Scenario: Dense index with binary-only metric
- **WHEN** `index_type` is a dense index and `metric_type` is one of `HAMMING`, `JACCARD`
- **THEN** initialization fails with an invalid-configuration error

#### Scenario: Binary metric removed in Milvus 2.6
- **WHEN** `metric_type` is `TANIMOTO`, `SUBSTRUCTURE` or `SUPERSTRUCTURE`
- **THEN** validation fails with an invalid-configuration error before any collection is created

### Requirement: Milvus binary vector dimension and data format validation
The Milvus adapter SHALL enforce that binary vector dimensions represent total bit counts divisible by 8 and that document values are ingested as raw byte sequences.

#### Scenario: Valid binary vector dimension
- **WHEN** a binary vector field has a bit dimension divisible by 8 (e.g. 128, 256, 768, 1536)
- **THEN** the field schema is created with the exact bit dimension and byte payloads of length `dim / 8` are inserted

#### Scenario: Invalid binary vector dimension not divisible by 8
- **WHEN** a binary vector field configuration specifies a dimension not divisible by 8
- **THEN** collection creation fails with a validation error indicating binary vector dimensions must be multiples of 8

#### Scenario: Batch sizing with binary payloads
- **WHEN** documents carry `bytes` vector values
- **THEN** batch size estimation counts each value by its byte length so batches split in proportion to the real payload

### Requirement: Milvus Lite binary vector restriction enforcement
The Milvus adapter SHALL reject binary vector field creation and binary index types when running under Milvus Lite (`auth_type: "lite"`), and flow validation SHALL reject a binary vector feature for Lite whatever the configured `index_type` is.

#### Scenario: Binary index type configured with Milvus Lite
- **WHEN** `auth_type="lite"` is configured alongside a binary index type (`BIN_FLAT`, `BIN_IVF_FLAT`)
- **THEN** adapter initialization raises an invalid configuration exception stating that binary vectors are not supported by Milvus Lite

#### Scenario: Binary vector feature with Milvus Lite and a dense index type
- **WHEN** `auth_type="lite"` is configured with `FLAT` and an upstream embeddings operator sets `quantization` to `binary` or `ubinary`
- **THEN** flow validation fails with an invalid configuration exception stating that binary vector features are not supported by Milvus Lite

### Requirement: Soft-deleted document chunk cleanup
When running in an incremental flow with soft-deleted documents present in the incremental metadata repository, the VectorDB operator SHALL resolve all soft-deleted source document IDs to their stored chunk primary keys across configured vector backends (OpenSearch, Milvus) and delete those chunks. If chunk deletion fails, the operator SHALL unmark the soft-deleted records in the incremental repository and fail the operator execution step.

#### Scenario: Soft-deleted source documents chunks removed from vector store
- **WHEN** the VectorDB operator executes and soft-deleted document IDs are present in the incremental repository
- **THEN** all stored chunk primary keys corresponding to those source document IDs are identified and deleted from the vector store

#### Scenario: VectorDB deletion failure triggers unmark rollback
- **WHEN** deleting chunks for soft-deleted documents fails in the vector store
- **THEN** the operator unmarks the soft-deleted records in the incremental metadata repository and raises an exception marking the node status as `FAILED`

### Requirement: Milvus vector mode

The Milvus adapter SHALL accept `vector_mode` with the values `dense`, `sparse`, `binary` and `gpu`. When `vector_mode` is not provided, the adapter SHALL resolve it from `add_sparse_vector` (`true` -> `sparse`), then from `index_type` (`BIN_*` -> `binary`, `GPU_*` -> `gpu`), and otherwise use `dense`.

#### Scenario: Explicit vector mode
- **WHEN** `vector_mode="gpu"` is configured
- **THEN** the adapter uses the GPU mode regardless of `add_sparse_vector`

#### Scenario: Legacy sparse flag
- **WHEN** `vector_mode` is unset and `add_sparse_vector=true`
- **THEN** the adapter resolves `vector_mode="sparse"`

#### Scenario: Conflicting sparse flag
- **WHEN** `add_sparse_vector=true` is configured together with a `vector_mode` other than `sparse`
- **THEN** the adapter raises a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`)

#### Scenario: Unknown vector mode
- **WHEN** `vector_mode` is not one of `dense`, `sparse`, `binary`, `gpu`
- **THEN** the adapter raises a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`)

### Requirement: Milvus GPU index types

The Milvus adapter SHALL accept the index types `GPU_CAGRA`, `GPU_IVF_FLAT`, `GPU_IVF_PQ` and `GPU_BRUTE_FORCE` in `vector_mode="gpu"` for standalone and remote Milvus deployments. The adapter SHALL NOT probe the host running the pipeline for a GPU and SHALL NOT change an explicitly configured index type based on local hardware.

#### Scenario: GPU index type is sent to the server as configured
- **WHEN** `vector_mode="gpu"` and `index_type="GPU_CAGRA"` are configured
- **THEN** the collection index is created with `GPU_CAGRA` and its default or configured parameters, regardless of the GPU hardware on the pipeline host

#### Scenario: CPU index type rejected in GPU mode
- **WHEN** `vector_mode="gpu"` is configured with `index_type="HNSW"`
- **THEN** the adapter raises a `DocpipeException` (status 400) listing the supported GPU index types

#### Scenario: GPU index type rejected for Milvus Lite
- **WHEN** a GPU index type is configured with `auth_type="lite"`
- **THEN** the adapter raises a `DocpipeException` (status 400) stating that GPU indexes are not supported by Milvus Lite

### Requirement: Milvus GPU metric and parameter validation

The adapter SHALL validate vector mode, index type, metric type and GPU parameters before connecting to Milvus, so the errors are also reported by flow validation when Milvus is unreachable.

#### Scenario: GPU index rejects COSINE
- **WHEN** `vector_mode="gpu"` is configured with `metric_type="COSINE"`
- **THEN** the adapter raises a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`) suggesting `IP` on normalized vectors or `L2`

#### Scenario: GPU_CAGRA graph degree constraint violated
- **WHEN** `index_type="GPU_CAGRA"` is configured with `graph_degree` greater than `intermediate_graph_degree` after merging defaults and user parameters
- **THEN** the adapter raises a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`)

#### Scenario: GPU_CAGRA non-integer parameter
- **WHEN** `graph_degree` or `intermediate_graph_degree` is neither an integer nor a numeric string
- **THEN** the adapter raises a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`); numeric strings such as `"64"` are compared as integers

#### Scenario: GPU_CAGRA valid parameters accepted
- **WHEN** `index_type="GPU_CAGRA"` is configured with `graph_degree` less than or equal to `intermediate_graph_degree`
- **THEN** the adapter accepts the configuration

#### Scenario: Flow validation without a Milvus connection
- **WHEN** a flow with an invalid configuration is validated and Milvus is not reachable
- **THEN** validation reports the configuration error and no Milvus client is created

### Requirement: Milvus GPU indexes by collection kind

GPU indexes SHALL apply only to dense `FLOAT_VECTOR` fields. Each vector field SHALL be indexed according to its own data type.

#### Scenario: Dense-only collection
- **WHEN** `vector_mode="gpu"` and every vector feature is a dense float vector
- **THEN** each vector field is indexed with the configured GPU index type and metric

#### Scenario: Binary-only collection
- **WHEN** `vector_mode="gpu"` and the only vector features are binary vectors
- **THEN** flow validation fails with a `DocpipeException` stating that GPU indexes only apply to dense float vectors

#### Scenario: Mixed dense and binary collection
- **WHEN** `vector_mode="gpu"` and the collection has both dense and binary vector features
- **THEN** the dense field uses the configured GPU index and the binary field uses `BIN_FLAT` with `HAMMING`

#### Scenario: Sparse-only collection
- **WHEN** `vector_mode="sparse"` and no dense vector feature is present
- **THEN** the GPU, binary and dense index checks are skipped and the sparse field uses `SPARSE_INVERTED_INDEX` with `BM25`

#### Scenario: Hybrid dense and sparse collection
- **WHEN** `vector_mode="sparse"` and a dense vector feature is present
- **THEN** the sparse field uses `SPARSE_INVERTED_INDEX` with `BM25`, and flow validation checks that the configured `index_type` is a CPU dense or GPU index type, that the `metric_type` is valid for that index family, and the `GPU_CAGRA` parameters

#### Scenario: Hybrid collection with invalid dense settings
- **WHEN** `vector_mode="sparse"`, a dense vector feature is present and `index_type="GPU_CAGRA"` is configured with `metric_type="COSINE"` (or `index_type` is not a dense or GPU index type)
- **THEN** flow validation fails with a `DocpipeException` (status 400, `OPERATOR_CONFIGURATION_INVALID`)

#### Scenario: Hybrid collection on Milvus Lite
- **WHEN** `vector_mode="sparse"`, a dense vector feature is present, `auth_type="lite"` and `index_type` is a GPU type or a CPU dense type other than `FLAT`
- **THEN** flow validation fails with a `DocpipeException` (status 400) stating that the index type is not supported by Milvus Lite

#### Scenario: Collection already exists
- **WHEN** the target collection already exists
- **THEN** the collection is not recreated and `vector_mode` and `index_type` are not applied to or compared with its existing indexes; only vector dimensions are validated

### Requirement: Milvus collection cleanup after index failure

When index creation fails after the collection was created, the adapter SHALL drop the collection so that no collection without an index remains.

#### Scenario: Index creation fails
- **WHEN** `create_index` (the sparse or the dense index) fails after `create_collection` succeeded
- **THEN** the adapter drops the collection and raises a `DocpipeException` carrying the original error

#### Scenario: Collection creation fails
- **WHEN** `create_collection` itself fails
- **THEN** no drop is attempted

#### Scenario: Cleanup drop fails
- **WHEN** dropping the collection also fails
- **THEN** the drop failure is logged and the original index error is still raised

### Requirement: Milvus dense mode unmapped content fallback
In dense vector mode, when the collection's content field is unmapped and `content` is available for vector DB, the Milvus adapter SHALL populate the content field from `content` if it fits within the 65,535 UTF-8 byte limit. If explicitly mapped, this fallback SHALL be skipped; if over-limit, the text SHALL be omitted with a warning.

#### Scenario: Dense mode with unmapped content within limit
- **WHEN** a dense-mode Milvus node processes documents without an explicit feature mapping targeting the collection's content field, and `content` is within 65,535 UTF-8 bytes
- **THEN** each document is indexed with its `content` text populated in the collection's content field alongside its vector embeddings

#### Scenario: Dense mode with explicit feature mapping targeting content
- **WHEN** a feature mapping explicitly targets the collection's content field
- **THEN** the automatic content fallback is skipped and the mapped feature's value is used

#### Scenario: Dense mode with unmapped content exceeding VARCHAR limit
- **WHEN** unmapped `content` text exceeds 65,535 UTF-8 bytes
- **THEN** the content field is left empty for that document with a warning logged, and the document is still indexed with its vector embeddings without failing

#### Scenario: Content feature unavailable for vector DB
- **WHEN** the `content` feature in `available_features` has `available_for_vector_db` set to `false`
- **THEN** the unmapped content fallback is not applied and the content field remains empty

### Requirement: Milvus per-row isolation of oversized VARCHAR values
The Milvus adapter SHALL validate the UTF-8 byte length of all `VARCHAR` fields against the 65,535 byte limit before batch insertion. When a row contains an explicitly mapped `VARCHAR` field exceeding this limit, the adapter SHALL reject only that row before batch submission, record it in `failed_docs`, and retain all other rows in the batch for insertion.

#### Scenario: Explicitly mapped over-limit text rejects only that row
- **WHEN** a batch contains a document whose explicitly mapped `content` or `VARCHAR` field exceeds 65,535 UTF-8 bytes alongside valid documents
- **THEN** the oversized document is rejected before insertion and recorded in `failed_docs` with its chunk ID and reason, while valid documents in the batch are inserted successfully

#### Scenario: Multi-byte text measured in UTF-8 bytes
- **WHEN** a document's `VARCHAR` field contains multi-byte characters that exceed 65,535 UTF-8 bytes even if the character count is below 65,535
- **THEN** the document is identified as oversized based on UTF-8 byte length and handled according to the VARCHAR length policy

#### Scenario: Non-VARCHAR fields bypass VARCHAR length check
- **WHEN** a document contains large text in a field mapped to a non-VARCHAR data type such as `JSON`
- **THEN** the field is not checked against the 65,535 UTF-8 byte `VARCHAR` limit and the document is batched normally

### Requirement: Milvus database environment variable resolution
`MilvusAdapter` SHALL resolve `${VAR}` environment variable references for `database` configuration using `resolve_env_var`, consistent with `host`, `uri`, `token`, `username`, and `password`.

#### Scenario: Standalone Milvus database resolves from environment variable
- **WHEN** `MilvusAdapter` is initialized with `auth_type: "standalone"` and `database: "${MILVUS_DATABASE}"` while `MILVUS_DATABASE` is set in the environment
- **THEN** `MilvusClient` receives the resolved database name instead of the literal `"${MILVUS_DATABASE}"` string

### Requirement: Milvus Lite OpenMP and gRPC lifecycle hardening
`MilvusClient` SHALL initialize PyTorch's OpenMP runtime before loading Milvus Lite (`faiss`) and SHALL configure `MILVUS_LITE_GRPC_OPTIONS` (`grpc.keepalive_permit_without_calls: False`) to prevent macOS OpenMP segfaults and idle gRPC `GOAWAY` disconnects.

#### Scenario: Milvus Lite connection initializes OpenMP and disables idle keepalive pings
- **WHEN** `MilvusClient` connects with `auth_type: "lite"`
- **THEN** `init_torch_openmp_before_milvus_lite()` executes before constructing `PyMilvusClient` with `MILVUS_LITE_GRPC_OPTIONS`

### Requirement: Load existing Milvus collection before stale-chunk lookup
`MilvusIndexManager` SHALL load an existing collection into memory via `load_collection()` after validating its schema so subsequent stale-chunk queries succeed even when the collection was released in a prior process.

#### Scenario: Existing collection is loaded before indexing
- **WHEN** `MilvusIndexManager` validates an existing Milvus collection
- **THEN** it calls `load_collection(collection_name=...)` before returning so stale primary key queries execute cleanly

### Requirement: Sparse index types are not selectable for Milvus
The Milvus `index_type` provider setting SHALL accept only index types that can be used for a dense, GPU or binary vector field. `SPARSE_INVERTED_INDEX` and `SPARSE_WAND` SHALL NOT be accepted, because the sparse field always uses a fixed `SPARSE_INVERTED_INDEX` with `BM25`.

#### Scenario: Sparse index type rejected at schema validation
- **WHEN** a Milvus `provider_config` sets `index_type` to `SPARSE_INVERTED_INDEX` or `SPARSE_WAND`
- **THEN** flow validation fails with an error naming `index_type` and listing the accepted values

#### Scenario: Operator metadata omits sparse index types
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the Milvus `index_type` `valid_values` contain `FLAT`, `IVF_FLAT`, `IVF_SQ8`, `IVF_PQ`, `HNSW`, `DISKANN`, `AUTOINDEX`, `GPU_CAGRA`, `GPU_IVF_FLAT`, `GPU_IVF_PQ`, `GPU_BRUTE_FORCE`, `BIN_FLAT`, `BIN_IVF_FLAT` and no sparse type

#### Scenario: Accepted values match the supported dense, GPU and binary types
- **WHEN** the accepted `index_type` values are compared with the dense, GPU and binary index types the Milvus adapter supports
- **THEN** the two sets are identical, so a supported type is never unselectable and an unsupported type is never selectable

#### Scenario: Hybrid collection still uses the fixed sparse index
- **WHEN** `add_sparse_vector=true` is configured with a valid dense `index_type`
- **THEN** the sparse field is still indexed with `SPARSE_INVERTED_INDEX` and `BM25`

### Requirement: Index selection applicability metadata
The operator metadata SHALL describe when each Milvus `index_type` and OpenSearch `algorithm` applies, in an additive `applicability` block under the matching `providers` entry. The existing `valid_values` and `default` of every attribute SHALL NOT change.

#### Scenario: Milvus index families and metrics
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** `providers.milvus.applicability` lists the families `cpu_dense` (`FLAT`, `IVF_FLAT`, `IVF_SQ8`, `IVF_PQ`, `HNSW`, `DISKANN`, `AUTOINDEX`; metrics `L2`, `IP`, `COSINE`), `gpu` (`GPU_CAGRA`, `GPU_IVF_FLAT`, `GPU_IVF_PQ`, `GPU_BRUTE_FORCE`; metrics `L2`, `IP`) and `binary` (`BIN_FLAT`, `BIN_IVF_FLAT`; metrics `HAMMING`, `JACCARD`)

#### Scenario: Binary family requires a binary feature
- **WHEN** the metadata is read
- **THEN** the `binary` family is marked as requiring an upstream feature of type `vector_binary`, and the `cpu_dense` and `gpu` families as applying to features of type `vector`

#### Scenario: Milvus Lite subset and default
- **WHEN** the metadata is read
- **THEN** `providers.milvus.applicability` states that `auth_type` `lite` allows only `FLAT` and defaults to `FLAT`

#### Scenario: OpenSearch engine to algorithm map
- **WHEN** the metadata is read
- **THEN** `providers.opensearch.applicability` maps `faiss` to `hnsw` and `ivf`, and `lucene`, `nmslib` and `jvector` to `hnsw` only

#### Scenario: Existing metadata is unchanged
- **WHEN** the metadata is read before and after this change
- **THEN** every existing attribute keeps the same `valid_values` and `default`, except the Milvus `index_type` `valid_values`, which lose the two sparse types

#### Scenario: Applicability matches the adapter validation
- **WHEN** an `index_type`, `metric_type` or `algorithm` combination is allowed by the `applicability` block for a given context
- **THEN** flow validation of the same combination reports no index-related error

### Requirement: Stored index type in resource metadata
For the Milvus and OpenSearch providers, `stored_resource_metadata` returned by flow enrichment SHALL include an `index_type` entry holding the index algorithm of an existing resource, or `null` when it cannot be determined. For Milvus it is the index type of the dense vector field; for OpenSearch it is the stored `algorithm`.

#### Scenario: Existing Milvus collection
- **WHEN** enrichment selects an existing Milvus collection whose dense vector field has an index of type `IVF_FLAT`
- **THEN** `stored_resource_metadata.index_type` is `IVF_FLAT`

#### Scenario: Existing OpenSearch index
- **WHEN** enrichment selects an existing OpenSearch index created with the `ivf` algorithm
- **THEN** `stored_resource_metadata.index_type` is `ivf`

#### Scenario: Index type unknown
- **WHEN** the selected resource has no readable index information, or no resource is selected
- **THEN** `stored_resource_metadata.index_type` is `null` and the existing `vector_similarity` and `dimension_size` entries are unaffected

#### Scenario: Unreachable vector store
- **WHEN** the vector store is unreachable during enrichment
- **THEN** the fallback `stored_resource_metadata` includes `index_type` as `null`

### Requirement: Milvus Lite default index type
When `auth_type` is `lite` and the user did not set `index_type`, the Milvus adapter SHALL use `FLAT`, so a Lite deployment works without an explicit index type. An explicitly set `index_type` SHALL be honored and validated as before.

#### Scenario: Lite without an index type
- **WHEN** a Milvus `provider_config` has `auth_type="lite"` and no `index_type`
- **THEN** flow validation passes and the collection index is created with `FLAT`

#### Scenario: Lite with an explicit unsupported index type
- **WHEN** `auth_type="lite"` and `index_type="HNSW"` are both set explicitly
- **THEN** flow validation fails with an error stating that `HNSW` is not supported by Milvus Lite and that `FLAT` is

#### Scenario: Non-Lite default is unchanged
- **WHEN** `auth_type` is not `lite` and `index_type` is not set
- **THEN** the index type is `HNSW` as before

### Requirement: Index configuration mismatches are reported by flow validation
Flow validation SHALL report an OpenSearch `engine`/`algorithm` mismatch and a Milvus index type that does not fit its metric type, deployment or upstream feature types, naming the offending values and the accepted alternatives, before any index or collection is created.

#### Scenario: OpenSearch algorithm not supported by the engine
- **WHEN** an OpenSearch node sets `engine="lucene"` and `algorithm="ivf"`
- **THEN** validation fails with an error naming both values and stating that `lucene` supports only `hnsw`

#### Scenario: Milvus index type with an incompatible metric
- **WHEN** a Milvus node sets a GPU `index_type` with `metric_type="COSINE"`, or a binary `index_type` with `metric_type="L2"`
- **THEN** validation fails with an error naming the index type, the metric and the metrics the index family accepts

#### Scenario: Milvus index type with an unsupported deployment or feature set
- **WHEN** a Milvus node sets a `BIN_*` index with no upstream `vector_binary` feature, or a GPU or non-`FLAT` index with `auth_type="lite"`
- **THEN** validation fails with an error naming the index type and the reason

#### Scenario: Valid selection from the applicability metadata
- **WHEN** a Milvus or OpenSearch node uses an `index_type` / `algorithm` and metric offered by the `applicability` block for its context
- **THEN** flow validation reports no error for that combination

### Requirement: Provider selection
The operator SHALL route all writes to the vector database selected by `provider` and described by `provider_config`. Operator metadata SHALL list every registered provider among the `provider` valid values and SHALL publish a `provider_config` field schema for each. Selecting one provider MUST NOT change the behavior of another.

#### Scenario: Unknown provider rejected
- **WHEN** a flow sets `provider` to a value that is not a registered provider
- **THEN** the operator fails to initialize with an error that names the unknown provider and lists the available providers

### Requirement: Input table contract
The operator SHALL require the document ID column (`doc_id_column`, default `doc_id_hash`) in its input table. It SHALL write every dense vector column that `available_features` marks as `type: "vector"` and `available_for_vector_db: true`. Chunked rows SHALL be read from `chunked_content`, either as an in-memory list or as memory-mapped file references. The `id` and `name` columns are optional; `name` is used for attribution and `id` for document identity (next requirement).

#### Scenario: Missing document ID column
- **WHEN** the input table lacks the configured document ID column
- **THEN** no objects are written, the input table is returned unchanged, and `node_status` is `FAILED`

#### Scenario: No dense vector column
- **WHEN** `available_features` declares no dense vector column available for the vector database and `add_sparse_vector` is false
- **THEN** no objects are written and `node_status` is `FAILED`

#### Scenario: Chunked row expands to one object per chunk
- **WHEN** a row has N chunks in `chunked_content` and N embeddings in each vector column
- **THEN** N objects are written for that document, each carrying its chunk text and one vector per vector column

### Requirement: Document identity
The operator SHALL identify a document by its `id` value when that value is present and non-empty, and by its document ID column value otherwise. That identity SHALL generate the document's chunk keys and drive the lookup and deletion of its stale chunks. Documents without a usable `id` MUST NOT share an identity.

#### Scenario: Null id on several documents
- **WHEN** two documents in one table have a null `id` and different document IDs
- **THEN** their chunk keys differ and the chunks of both documents are persisted

#### Scenario: Missing id column still requests cleanup
- **WHEN** the input table has no `id` column
- **THEN** the stale-chunk lookup is called with each document's document ID, and chunk keys are generated from that same value

#### Scenario: Null id still requests cleanup
- **WHEN** a document's `id` is null
- **THEN** the stale-chunk lookup is called with that document's document ID, and chunks that the lookup returns and the run no longer produces are deleted

### Requirement: Sparse retrieval mode
The operator SHALL read the top-level `add_sparse_vector` flag (default false) and pass it to the provider. When it is true, dense vector columns are optional: with none, the operator SHALL detect no dimensions and continue, and with some, it SHALL detect dimensions for them as usual. The `sparse_embeddings` feature MAY be mapped. Whether a provider stores sparse vectors or scores text on the server is defined by that provider's own capability.

#### Scenario: Sparse-only run
- **WHEN** `add_sparse_vector` is true, `available_features` declares no dense vector column, and the chunks are provided in memory
- **THEN** the dimension mapping is empty, the run is not marked `FAILED` for lack of vectors, and each chunk is written with its text and no dense vector

#### Scenario: Sparse and dense run
- **WHEN** `add_sparse_vector` is true and `available_features` declares a dense vector column
- **THEN** the dimensions of the dense columns are detected and each chunk is written with its dense vector as well

#### Scenario: Provider that stores no sparse vector
- **WHEN** `add_sparse_vector` is true and the mappings include `sparse_embeddings`
- **THEN** a provider that does not store sparse vectors accepts the mapping and ignores it

### Requirement: Adapter release after flow validation
When the operator is constructed for flow validation (the `validating_flow` configuration key is set), `validate()` SHALL release the adapter's resources before it returns, whether validation succeeds or raises. The release SHALL NOT depend on `transform()` running. A provider that fails after opening a connection during construction SHALL release that connection before raising.

#### Scenario: Validation completes
- **WHEN** an operator constructed for flow validation finishes `validate()` without error
- **THEN** the adapter's `close()` has been called exactly once

#### Scenario: Validation raises
- **WHEN** an operator constructed for flow validation raises from `validate()`
- **THEN** the adapter's `close()` has been called before the error propagates

#### Scenario: Normal run is unaffected
- **WHEN** an operator constructed for a normal run calls `validate()` and then `transform()`
- **THEN** `validate()` does not close the adapter and `transform()` still closes it once in its `finally` block

### Requirement: Transform output and metadata contract
The operator SHALL return its input table unchanged as the single output table. It SHALL return metadata containing `documents_in_scope` (unique documents), `processed_docs`, `failed_docs_count`, `failed_docs`, `skipped_docs_count`, `skipped_docs`, `total_chunks_to_index`, `chunks_indexed_successfully`, `chunks_failed_to_index`, `number_of_batches`, and `node_status`.

#### Scenario: Successful write
- **WHEN** every chunk of every document is written
- **THEN** `chunks_indexed_successfully` equals `total_chunks_to_index`, `failed_docs_count` is 0, and the output table equals the input table

#### Scenario: Row without a document ID is skipped
- **WHEN** a row's document ID value is empty
- **THEN** that row is recorded in `skipped_docs` with reason "Missing document ID" and the remaining rows are still written

### Requirement: Stale chunk cleanup failures are reported
When removing stale chunks of a re-ingested document fails for some chunks, the operator SHALL log a warning with the number of chunks that were not removed and SHALL still write the new chunks.

#### Scenario: Some stale chunks cannot be deleted
- **WHEN** the provider reports 2 failed deletions among the stale chunks of a re-ingested document
- **THEN** a warning states that 2 stale chunks were not removed, and the new chunks are still written

### Requirement: Provider validation hook and exception pass-through
`validate()` SHALL call the selected provider's optional configuration-validation hook, which appends provider-specific problems to `errors` and notices to `warnings`; a provider that does not implement it SHALL be unaffected. When the provider raises a `DocpipeException` while the adapter is being created, the operator SHALL raise that exception unchanged. Any other exception SHALL still be wrapped as a `DocpipeException` that names the provider and keeps the original as its cause.

#### Scenario: Provider reports problems through validate
- **WHEN** a provider's hook finds two problems and `validate()` is called
- **THEN** both messages appear in `errors`, and validation does not stop at the first one

#### Scenario: Provider without the hook
- **WHEN** `validate()` is called for a provider that does not implement the hook
- **THEN** no error or warning is added by the hook step

#### Scenario: DocpipeException from an adapter
- **WHEN** adapter creation raises a `DocpipeException` with status code 400
- **THEN** the operator raises the same exception, with the same status code and message, and does not wrap it

#### Scenario: Other exception from an adapter
- **WHEN** adapter creation raises a `ValueError`
- **THEN** the operator raises a `DocpipeException` that names the provider and has the `ValueError` as its cause
