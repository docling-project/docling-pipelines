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
  - `client.py`: Manages database connections and connection pooling via the official `singlestoredb` Python client with SSL/TLS support and error sanitization.
  - `config.py`: `SingleStoreConfig` Pydantic model for validating connection parameters (`host`, `port` default 3306, `user`, `password`, `database`, `table_name`, `ssl_mode`, `ssl_ca`, timeouts, `index_type`, `distance_metric`, `batch_size`), with `SECRET_FIELDS = ("password",)`.
  - `index_manager.py`: Manages table creation with vector columns (`VECTOR(dim, F32)`), primary keys (`pk`), document identity columns (`document_id`, `document_name`), vector indexes (`VECTOR INDEX`), full-text indexes (`FULLTEXT USING VERSION 2`), and schema validation against existing tables (including vector dimension and distance metric compatibility).
  - `batch_processor.py`: Handles batch upserts using `INSERT INTO ... ON DUPLICATE KEY UPDATE`, stale-chunk cleanup with chunked `IN (...)` queries (batch size 500), ID-based deletions, chunk PK generation, and document count queries.
  - `resource_metadata.py`: Implements live metadata inspection (`SingleStoreResourceMetadata`) querying `information_schema.tables` and `information_schema.columns` for flow enrichment.
- **Lazy registration** of `singlestore` in `src/docpipe/core/operators/vectordb/vectordb_operator.py` via `VectorStoreFactory.register_lazy`.
- **Secret Management & Operator Wiring.** Register `SingleStoreConfig` in `VectorDBOperator._get_secret_fields_by_provider()` and in `_get_vectordb_provider_schemas()` to support `vault://` credential references and sensitive masking in published metadata.
- **Flow enrichment.** `VectorDBMetadataFetcher` routes `singlestore` to `SingleStoreResourceMetadata` to populate `available_resources` (tables), `selected_resource_schema`, `feature_mappings`, and `stored_resource_metadata`.
- **Constants.** Add `OperatorConstants.VectorDB.SINGLESTORE` and SingleStore-specific configuration keys.
- **Dependencies.** Add `singlestoredb` as a pinned core dependency in `pyproject.toml` and `slim/pyproject.toml`, behind a dependency resolution gate.
- **Testing & Documentation.** Unit tests for all adapter components, real-server Docker integration test suite (`deployments/docker/docker-compose.singlestore.yml`), sample flow at `sample_flows/vectordb/singlestore_integration.json`, and updated reference docs in `README.md`, `ARCHITECTURE.md`, `USER_GUIDE_PIPELINE_SETUP.md`, `docs/operators/vectordb/vectordb_readme.md`, and `docs/reference/OPERATORS.md`.

### Frontend

- **Provider Configuration Map.** Add `singlestore` to `VECTORDB_PROVIDERS` and `PROVIDER_CONFIG_MAP` with resource key `table_name`, supported distance metrics (`DOT_PRODUCT`, `EUCLIDEAN_DISTANCE`), vector index types (`HNSW_FLAT`, `IVF_FLAT`, `FLAT`), and BM25/Fulltext support.
- **Provider Subfolder Layout.** Colocate SingleStore connection components and validation helpers in `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/providers/singlestore/`.
- **Connection & Authentication Controls.** Host, Port (default 3306), Database, Table Name, User, Password (via `VaultInput` with `$VAR`, `${VAR}`, and `vault://` support), SSL mode dropdown (`disable`, `require`, `verify_ca`, `verify_identity`), and CA bundle path (`ssl_ca`).
- **Validation & Tearsheet Gating.** Inline validation for required connection parameters before opening feature mapping tearsheets.
- **Localization.** Add strings to `VectorDB.messages.ts` and regenerate `messages_en.json` via `npm run extract:messages`.

## Capabilities

### New Capabilities

- `backend/vectordb-singlestore`: The SingleStore provider contract for the `vectordb` operator: provider registration, configuration validation, connection and authentication, table creation and validation, vector index management, upsert and stale-chunk cleanup, failure attribution, and flow enrichment metadata.

### Modified Capabilities

- `backend/vectordb-operator`: Provider-agnostic contract extended to document SingleStore alongside OpenSearch, Milvus, and Weaviate.
- `frontend/properties-panel`: VectorDB panel configuration extended to support the `singlestore` provider.

## Rollout

Delivered as stacked pull requests:
1. **Backend API PR** (branch `single_store`): Core adapter implementation, factory registration, secret fields wiring, metadata enrichment, unit tests, Docker integration suite, sample flow, and documentation.
2. **Frontend UI PR** (branch `single_store_frontend`, stacked on the backend PR; tasks section 5 and 6.3): Properties panel provider components, tearsheet integration, validation helpers, localization messages, and component unit tests.

## Non-goals

- Relational query / join capabilities beyond the `VectorStorePort` interface contract.
- Custom vector quantization algorithms outside SingleStore's native vector index options.
- Modifying other VectorDB provider adapters (OpenSearch, Milvus, Weaviate).
- Automatic database creation (the target `database` must exist on the SingleStore cluster; table creation is managed).
- Rowstore vector indexing (SingleStore vector and fulltext indexes are supported on columnstore tables).
