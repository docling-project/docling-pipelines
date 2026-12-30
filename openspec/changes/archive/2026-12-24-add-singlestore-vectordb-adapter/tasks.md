# Tasks

## 1. Backend Core & Configuration

- [x] 1.1 [backend] Run dependency gate for `singlestoredb`: inspect transitive dependencies (`pydantic`, `cryptography`), verify compatibility with Python 3.12, add `singlestoredb` as a pinned core dependency in `pyproject.toml` and `slim/pyproject.toml`, regenerate lockfiles via `uv lock`, and sync the environment with `uv pip install -e ".[dev]"`.
- [x] 1.2 [backend] In `src/docpipe/core/constants/operator_constants.py`, add `SINGLESTORE: Final[str] = "singlestore"` and SingleStore-specific keys to `OperatorConstants.VectorDB` (`DATABASE`, `TABLE_NAME`, `SSL_MODE`, `SSL_CA`).
- [x] 1.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/config.py` defining `SingleStoreConfig` (Pydantic model) with:
  - `SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("password",)`
  - Fields: `database`, `table_name`, `host` (default `localhost`), `port` (default 3306), `user` (default `root`), `password` (masked), `ssl_mode` (`disable`, `require`, `verify_ca`, `verify_identity`), `ssl_ca` (optional CA path), `index_type` (`hnsw_flat`, `ivf_flat`, `flat`), `distance_metric` (`dot_product`, `euclidean_distance`), `batch_size` (default 100), timeouts.
  - Validation: Database/table naming regex `^[a-zA-Z_][a-zA-Z0-9_]*$`, and security rule rejecting `password` when `ssl_mode == "disable"`.
- [x] 1.4 [backend] Add unit tests for `SingleStoreConfig` in `tests/unit/operators/vectordb/test_singlestore_config.py` covering field defaults, regex validation, sensitive masking, `$VAR`/`${VAR}` resolution, and plaintext credential rejection.

## 2. SingleStore Client & Index Manager

- [x] 2.1 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/client.py` (`SingleStoreClient`) holding a single connection via `singlestoredb` (the driver provides no pool), SSL/TLS context configuration (`ssl_mode`, `ssl_ca`), parameterized query execution, connection lifecycle (`close`), and secret redaction on exceptions and log records.
- [x] 2.2 [backend] Add unit tests for `SingleStoreClient` in `tests/unit/operators/vectordb/test_singlestore_client.py` with driver connection calls mocked, covering SSL mappings, parameterized executions, secret sanitization, and error code propagation.
- [x] 2.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/index_manager.py` (`SingleStoreIndexManager`) for:
  - PyArrow data type to SingleStore SQL column type mapping.
  - Columnstore table creation with `pk VARCHAR(255) PRIMARY KEY`, `document_id VARCHAR(255)`, `vector_embeddings VECTOR(dim, F32)`, and `KEY (document_id)`.
  - Vector index creation (`VECTOR INDEX idx_vector (vector_col) INDEX_OPTIONS '{"index_type": "...", "metric_type": "..."}'`).
  - Full-text search index creation (`FULLTEXT USING VERSION 2`) when `add_sparse_vector: true`.
  - Existing table schema validation (column presence, vector dimension match, and distance metric match against existing index).
- [x] 2.4 [backend] Add unit tests for `SingleStoreIndexManager` in `tests/unit/operators/vectordb/test_singlestore_index_manager.py` covering DDL generation, type mappings, metric validation, and dimension mismatch rejections.

## 3. Batch Processor, Adapter & Metadata Fetcher

- [x] 3.1 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/batch_processor.py` (`SingleStoreBatchProcessor`) for:
  - Document chunk preparation and deterministic primary key generation (`generate_positional_pk`).
  - Multi-row `INSERT INTO ... ON DUPLICATE KEY UPDATE` batch upserts according to `batch_size`.
  - Chunked `get_chunk_ids_for_documents` and `delete_documents_by_ids` (chunk size 500) to protect against SQL statement limits.
  - Document counting and querying by document names.
- [x] 3.2 [backend] Add unit tests for `SingleStoreBatchProcessor` in `tests/unit/operators/vectordb/test_singlestore_batch_processor.py`.
- [x] 3.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/adapter.py` (`SingleStoreAdapter`) implementing `VectorStorePort`, decorated with `@register_vector_store`, and providing the `validate_configuration` hook.
- [x] 3.4 [backend] In `src/docpipe/core/operators/vectordb/vectordb_operator.py`:
  - Register `singlestore` lazily with `VectorStoreFactory.register_lazy`.
  - Include `SingleStoreConfig` in `_get_secret_fields_by_provider()` and `_get_vectordb_provider_schemas()`.
  - Update `get_metadata()` provider descriptions to list SingleStore.
  - Ensure `VectorDBOperator.validate()` releases the adapter after flow validation.
- [x] 3.5 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/resource_metadata.py` (`SingleStoreResourceMetadata`) inspecting `information_schema.tables`, `information_schema.columns`, and index statistics, and wire it into `VectorDBMetadataFetcher` in `src/docpipe/core/operators/vectordb/metadata_fetcher.py`.
- [x] 3.6 [backend] Add unit tests for `SingleStoreAdapter`, `SingleStoreResourceMetadata`, and `VectorDBOperator` SingleStore integration in `tests/unit/operators/vectordb/test_singlestore_adapter.py`, `test_singlestore_resource_metadata.py`, and `test_vectordb_operator.py`.

## 4. Documentation, Sample Flows & Container Tests

- [x] 4.1 [backend] Create `deployments/docker/docker-compose.singlestore.yml` (test-only SingleStore container setup) and add manual integration test suite in `tests/integration/singlestore/test_singlestore_with_container.py`.
- [x] 4.2 [backend] Create `sample_flows/vectordb/singlestore_integration.json` demonstrating an end-to-end ingestion pipeline writing to SingleStore.
- [x] 4.3 [backend] Update documentation: `README.md`, `ARCHITECTURE.md`, `USER_GUIDE_PIPELINE_SETUP.md`, `docs/operators/vectordb/vectordb_readme.md`, and `docs/reference/OPERATORS.md`.

## 5. Verification & OpenSpec Validation

- [x] 5.1 [backend] Run `openspec validate add-singlestore-vectordb-adapter --strict`.
- [x] 5.2 [backend] Run `pytest tests/unit/operators/vectordb/`.
