# backend/vectordb-operator Specification Delta

## Purpose
Extends the existing `backend/vectordb-operator` requirements so that `db2` is a supported vector database provider alongside the other registered providers. The change modifies the existing provider-agnostic requirements (provider selection, operator metadata introspection, the unconfigured-provider enrichment scenario, and sparse retrieval mode, which now lets a provider without sparse support reject `add_sparse_vector`) instead of adding duplicates; Db2-specific behavior lives in `backend/vectordb-db2`.

## MODIFIED Requirements

### Requirement: Provider selection
The operator SHALL route all writes to the vector database selected by `provider` and described by `provider_config`. Operator metadata SHALL list every registered provider among the `provider` valid values, including `db2`, and SHALL publish a `provider_config` field schema for each. Selecting one provider MUST NOT change the behavior of another.

#### Scenario: Unknown provider rejected
- **WHEN** a flow sets `provider` to a value that is not a registered provider
- **THEN** the operator fails to initialize with an error that names the unknown provider and lists the available providers

#### Scenario: Db2 provider selection
- **WHEN** a `vectordb` node is configured with `provider: "db2"`
- **THEN** the operator creates and delegates operations to the `Db2Adapter` instance loaded via `VectorStoreFactory`
- **AND** the behavior of the other registered providers is unchanged

### Requirement: Operator metadata and parameter introspection
The operator SHALL expose its configurable parameters, defaults, and data types via `get_metadata()` for API introspection without including `create_index`. The `provider` attribute SHALL list `db2` among its valid values, and `provider_config.providers.db2` SHALL expose the field schema derived from `Db2Config` without requiring the optional `ibm_db` package to be installed.

#### Scenario: Operator metadata query
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the metadata response includes parameter definitions for provider, doc ID column, vector dimensions, and sparse vector settings, and excludes `create_index`

#### Scenario: Operator metadata provider schema
- **WHEN** `VectorDBOperator.get_metadata()` is invoked
- **THEN** the `provider` attribute includes `db2` in its valid values
- **AND** `provider_config.providers.db2` exposes the Pydantic JSON schema derived from `Db2Config`, with `password` marked sensitive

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
- **WHEN** an OpenSearch, Milvus, Weaviate, SingleStore, or Db2 node has an absent, empty-object, null, or blank-string `provider_config`
- **THEN** enrichment succeeds without opening a connection and omits live resource metadata from that node
- **AND** provider-specific mappable features remain projected and normalized, while `input_features` retains the upstream feature set

### Requirement: Sparse retrieval mode
The operator SHALL read the top-level `add_sparse_vector` flag (default false) and pass it to the provider. When it is true, dense vector columns are optional: with none, the operator SHALL detect no dimensions and continue, and with some, it SHALL detect dimensions for them as usual. The `sparse_embeddings` feature MAY be mapped. Whether a provider stores sparse vectors or scores text on the server is defined by that provider's own capability. A provider whose own capability does not support sparse mode SHALL reject `add_sparse_vector: true` with a `DocpipeException` (`status_code=400`, `error_code=OPERATOR_CONFIGURATION_INVALID`) whose message names the provider, instead of ignoring the flag.

#### Scenario: Sparse-only run
- **WHEN** `add_sparse_vector` is true, the provider supports sparse mode, `available_features` declares no dense vector column, and the chunks are provided in memory
- **THEN** the dimension mapping is empty, the run is not marked `FAILED` for lack of vectors, and each chunk is written with its text and no dense vector

#### Scenario: Sparse and dense run
- **WHEN** `add_sparse_vector` is true, the provider supports sparse mode, and `available_features` declares a dense vector column
- **THEN** the dimensions of the dense columns are detected and each chunk is written with its dense vector as well

#### Scenario: Provider that stores no sparse vector
- **WHEN** `add_sparse_vector` is true, the mappings include `sparse_embeddings`, and the provider supports sparse mode by scoring text on the server
- **THEN** the provider accepts the mapping and ignores it

#### Scenario: Provider without sparse support
- **WHEN** `add_sparse_vector` is true and the provider's own capability does not support sparse mode, as for Db2
- **THEN** the operator reports an invalid-configuration error that names the provider, and nothing is written
