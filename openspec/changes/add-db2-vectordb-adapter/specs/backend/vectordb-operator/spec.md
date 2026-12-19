# backend/vectordb-operator Specification Delta

## Purpose
Extends the existing `backend/vectordb-operator` requirements so that `db2` is a supported vector database provider alongside the other registered providers. The change modifies the existing provider-agnostic requirements (provider selection, operator metadata introspection, and the unconfigured-provider enrichment scenario) instead of adding duplicates; Db2-specific behavior lives in `backend/vectordb-db2`.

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
The vector database adapters SHALL provide live resource introspection for flow enrichment endpoints, retrieving available indices, collections, or tables, existing schema definitions (including dense, sparse, and binary vector dimensions and index information), supporting collections with `FLOAT_VECTOR` or `BINARY_VECTOR` fields, and resolving default feature mappings while preserving upstream dynamic feature descriptions.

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
- **WHEN** an OpenSearch, Milvus, Weaviate, or Db2 node has an absent, empty-object, null, or blank-string `provider_config`
- **THEN** enrichment succeeds without opening a connection and omits live resource metadata from that node
- **AND** provider-specific mappable features remain projected and normalized, while `input_features` retains the upstream feature set
