# backend/vectordb-operator Specification

## Purpose

The VectorDB operator ingests vectorized chunk embeddings and document metadata from PyArrow tables into supported vector database backends (OpenSearch, Milvus, Weaviate, SingleStore). It supports dense, sparse, and hybrid vector indexing, automatic embedding dimension detection, index/collection/table lifecycle management, schema validation, stale chunk cleanup, flow enrichment resource introspection, and detailed execution failure metrics.

## MODIFIED Requirements

### Requirement: Vector store resource metadata and flow enrichment
The vector database adapters SHALL provide live resource introspection for flow enrichment endpoints, retrieving available indices/collections/tables, existing schema definitions (including dense, sparse, and binary vector dimensions and index information), supporting collections with `FLOAT_VECTOR` or `BINARY_VECTOR` fields and tables with `VECTOR` columns, and resolving default feature mappings while preserving upstream dynamic feature descriptions. Enrichment SHALL tolerate absent, empty, null, or blank provider configuration without opening a connection.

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
