# Tasks

## 1. Backend Core & Configuration

- [ ] 1.1 [backend] Add `singlestoredb` dependency to `pyproject.toml` and `slim/pyproject.toml`, run `uv lock`, and sync the virtual environment.
- [ ] 1.2 [backend] Add `SINGLESTORE: Final[str] = "singlestore"` and SingleStore config keys in `src/docpipe/core/constants/operator_constants.py`.
- [ ] 1.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/config.py` with `SingleStoreConfig` Pydantic model (fields: `database`, `table_name`, `host`, `port`, `user`, `password`, `ssl_mode`, `index_type`, `distance_metric`, `batch_size`).
- [ ] 1.4 [backend] Add unit tests for `SingleStoreConfig` in `tests/unit/operators/vectordb/test_singlestore_config.py`.

## 2. SingleStore Client & Index Manager

- [ ] 2.1 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/client.py` (`SingleStoreClient`) handling connection pooling, SSL/TLS, parameterized query execution, and secret redaction.
- [ ] 2.2 [backend] Add unit tests for `SingleStoreClient` in `tests/unit/operators/vectordb/test_singlestore_client.py`.
- [ ] 2.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/index_manager.py` (`SingleStoreIndexManager`) for table creation, schema validation, `VECTOR` column management, and `VECTOR INDEX` / `FULLTEXT` index creation.
- [ ] 2.4 [backend] Add unit tests for `SingleStoreIndexManager` in `tests/unit/operators/vectordb/test_singlestore_index_manager.py`.

## 3. Batch Processor, Adapter & Metadata Fetcher

- [ ] 3.1 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/batch_processor.py` (`SingleStoreBatchProcessor`) for `INSERT ... ON DUPLICATE KEY UPDATE` batch upserts, chunk ID lookups, and deletions.
- [ ] 3.2 [backend] Add unit tests for `SingleStoreBatchProcessor` in `tests/unit/operators/vectordb/test_singlestore_batch_processor.py`.
- [ ] 3.3 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/adapter.py` (`SingleStoreAdapter`) implementing `VectorStorePort` and decorated with `@register_vector_store`.
- [ ] 3.4 [backend] Register `singlestore` adapter lazily in `src/docpipe/core/operators/vectordb/vectordb_operator.py` via `VectorStoreFactory.register_lazy`.
- [ ] 3.5 [backend] Create `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/resource_metadata.py` (`SingleStoreResourceMetadata`) and wire it into `VectorDBMetadataFetcher` in `src/docpipe/core/operators/vectordb/metadata_fetcher.py`.
- [ ] 3.6 [backend] Add unit tests for `SingleStoreAdapter` and `SingleStoreResourceMetadata` in `tests/unit/operators/vectordb/test_singlestore_adapter.py` and `test_singlestore_resource_metadata.py`.

## 4. Documentation & Sample Flows

- [ ] 4.1 [backend] Create `sample_flows/vectordb/singlestore_integration.json` demonstrating an end-to-end ingestion pipeline writing to SingleStore.
- [ ] 4.2 [backend] Update `docs/operators/vectordb/vectordb_readme.md` and `docs/reference/OPERATORS.md` with SingleStore configuration reference and examples.

## 5. Frontend Properties Panel

- [ ] 5.1 [frontend] In `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/constants.ts`, add `SINGLESTORE: 'singlestore'` to `VECTORDB_PROVIDERS` and add its `PROVIDER_CONFIG_MAP` entry with table/index defaults and distance metrics.
- [ ] 5.2 [frontend] Create `vectordb-singlestore.ts` with connection and index parameter validation functions.
- [ ] 5.3 [frontend] In `VectorDB.tsx`, render SingleStore connection fields (Host, Port, Database, Table Name, User, Password with `VaultInput`, SSL mode) and index options when `provider === 'singlestore'`.
- [ ] 5.4 [frontend] Add unit tests for SingleStore panel rendering and validation in `frontend/tests/unit/components/PropertiesPanel/CustomPanels/VectorDB/`.

## 6. Verification & OpenSpec Validation

- [ ] 6.1 [both] Run `openspec validate add-singlestore-vectordb-adapter --strict`.
- [ ] 6.2 [both] Run test suites (`pytest tests/unit/operators/vectordb/` and frontend vitest).
