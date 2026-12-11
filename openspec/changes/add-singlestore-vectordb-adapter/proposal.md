# Proposal

## Why

The `vectordb` operator in Docling Pipelines currently supports OpenSearch, Milvus, and Weaviate. SingleStore (SingleStoreDB / formerly MemSQL) is a distributed SQL database widely used in enterprise data platforms for real-time analytics and generative AI, offering native vector search (`VECTOR(N, F32)` type, vector indexes such as `HNSW_FLAT` and `IVF_FLAT`, and vector similarity functions `DOT_PRODUCT` and `EUCLIDEAN_DISTANCE`) alongside relational and full-text search capabilities.

Teams operating SingleStore as their enterprise vector and relational store currently cannot use Docling Pipelines as their document ingestion and chunking pipeline without authoring custom operators. Docling Pipelines' hexagonal architecture for the `vectordb` operator (`VectorStorePort`, `VectorStoreFactory` with lazy loading, and per-provider Pydantic configuration) enables adding SingleStore as a first-class vector store provider without modifying the operator's core contract.

A backend adapter alone is insufficient for a complete user experience. The VectorDB operator UI properties panel dynamically surfaces provider configuration, authentication, database/table selection, distance metrics, and feature mapping tearsheets. Adding SingleStore requires extending both the backend vector store adapter layer and the frontend properties panel.

**Layer:** Full-stack. The backend gains a new storage adapter (`singlestore`), metadata enrichment, client dependency, tests, documentation, and a sample flow. The frontend properties panel gains SingleStore provider controls, connection inputs, and feature mapping tearsheet integration.

## What Changes

### Backend

- **New `singlestore` VectorDB adapter** at `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/`:
  - `adapter.py`: Implements `VectorStorePort` (`SingleStoreAdapter`).
  - `client.py`: Manages database connections and connection pooling via DB-API (`singlestoredb` / PyMySQL) with SSL/TLS support and error sanitization.
  - `config.py`: `SingleStoreConfig` Pydantic model for validating connection parameters (`host`, `port` default 3306, `user`, `password`, `database`, `table_name`, `ssl_mode`, timeouts, `index_type`, `distance_metric`, `batch_size`).
  - `index_manager.py`: Manages table creation with vector columns (`VECTOR(dim, F32)`), primary keys (`pk`), document identity columns (`document_id`, `document_name`), vector indexes (`VECTOR INDEX`), full-text indexes (`FULLTEXT`), and schema validation against existing tables.
  - `batch_processor.py`: Handles batch upserts using `INSERT INTO ... ON DUPLICATE KEY UPDATE` (or `REPLACE INTO`), stale-chunk cleanup, ID-based deletions, chunk PK generation, and document count queries.
  - `resource_metadata.py`: Implements live metadata inspection (`SingleStoreResourceMetadata`) querying `information_schema.tables` and `information_schema.columns` for flow enrichment.
- **Lazy registration** of `singlestore` in `src/docpipe/core/operators/vectordb/vectordb_operator.py` via `VectorStoreFactory.register_lazy`.
- **Flow enrichment.** `VectorDBMetadataFetcher` routes `singlestore` to `SingleStoreResourceMetadata` to populate `available_resources` (tables), `selected_resource_schema`, `feature_mappings`, and `stored_resource_metadata`.
- **Constants.** Add `OperatorConstants.VectorDB.SINGLESTORE` and SingleStore-specific configuration keys.
- **Dependencies.** Add `singlestoredb` as an optional / pinned dependency in `pyproject.toml` and `slim/pyproject.toml`.
- **Testing & Documentation.** Unit tests for all adapter components, sample flow at `sample_flows/vectordb/singlestore_integration.json`, and updated reference docs in `docs/operators/vectordb/vectordb_readme.md` and `docs/reference/OPERATORS.md`.

### Frontend

- **Provider Configuration Map.** Add `singlestore` to `VECTORDB_PROVIDERS` and `PROVIDER_CONFIG_MAP` with resource key `table_name`, supported distance metrics (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`), vector index types (`HNSW_FLAT`, `IVF_FLAT`, `FLAT`), and BM25/Fulltext support.
- **Connection & Authentication Controls.** Host, Port (default 3306), Database, Table Name, User, Password (via `VaultInput` with `$VAR`, `${VAR}`, and `vault://` support), and SSL/TLS toggle.
- **Validation & Tearsheet Gating.** Inline validation for required connection parameters before opening feature mapping tearsheets.

## Capabilities

### New Capabilities

- `backend/vectordb-singlestore`: The SingleStore provider contract for the `vectordb` operator: provider registration, configuration validation, connection and authentication, table creation and validation, vector index management, upsert and stale-chunk cleanup, failure attribution, and flow enrichment metadata.

### Modified Capabilities

- `frontend/properties-panel`: VectorDB panel configuration extended to support the `singlestore` provider.

## Rollout

Delivered as stacked pull requests:
1. **Backend API PR**: Core adapter implementation, factory registration, metadata enrichment, unit tests, sample flow, and documentation.
2. **Frontend UI PR**: Properties panel controls, tearsheet integration, validation helpers, and component unit tests.

## Non-goals

- Relational query / join capabilities beyond the `VectorStorePort` interface contract.
- Custom vector quantization algorithms outside SingleStore's native vector index options.
- Modifying other VectorDB provider adapters (OpenSearch, Milvus, Weaviate).
- Automatic database creation (the target `database` must exist on the SingleStore cluster; table creation is managed).
