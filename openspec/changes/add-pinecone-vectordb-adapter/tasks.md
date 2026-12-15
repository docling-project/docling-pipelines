# Tasks

## 1. Dependencies and Constants

- [ ] 1.1 Add `pinecone>=5.0.0` as an optional dependency in `pyproject.toml` under `[project.optional-dependencies]` (`pinecone = ["pinecone>=5.0.0"]`), regenerate `uv.lock`, and sync virtual environment.
- [ ] 1.2 Add Pinecone constants in `src/docpipe/core/constants/operator_constants.py` under `OperatorConstants.VectorDB`: `PINECONE = "pinecone"`, `CLOUD`, `REGION`, `SPEC_TYPE`, `POD_TYPE`, `REPLICAS`, `PODS`, `INDEX_READY_TIMEOUT`.

## 2. Configuration Model and Client

- [ ] 2.1 Implement `PineconeConfig` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/config.py` with Pydantic validation, secret fields, environment reference resolution, and error sanitization. **Ensure `config.py` does not import `pinecone` at module level** so lazy loading and metadata inspection work without `pinecone` installed.
- [ ] 2.2 Implement `PineconeClient` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/client.py` with SDK connection management, secret redaction, and graceful closure.
- [ ] 2.3 Implement unit tests for configuration and client in `tests/unit/operators/vectordb/test_pinecone_config.py` and `tests/unit/operators/vectordb/test_pinecone_client.py` (with mocked Pinecone SDK).

## 3. Index Management and Schema Validation

- [ ] 3.1 Implement `PineconeIndexManager` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/index_manager.py` for index creation (`ServerlessSpec` / `PodSpec`), asynchronous readiness polling with exponential backoff / timeout, existence checking, and dimension/metric validation. Enforce keyword-only arguments for multi-parameter methods.
- [ ] 3.2 Implement unit tests for index management in `tests/unit/operators/vectordb/test_pinecone_index_manager.py` (covering asynchronous readiness polling, dimension mismatch, and serverless/pod creation).

## 4. Batch Processing, Upserts, and Deletions

- [ ] 4.1 Implement `PineconeBatchProcessor` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/batch_processor.py` for chunk preparation, positional PK generation via `generate_positional_pk` (`{sha3_512(file_id)}_chunk_{chunk_index}`), strict metadata serialization conforming to Pinecone types (pruning `None`, serializing nested objects to JSON strings), batch upserting, OpenSearch/Weaviate-standard failed-item shape (`{"index": {"_id": chunk_pk, "error": {"reason": ...}}}`), stale chunk lookup via prefix (`{sha3_512(doc_id)}_chunk_`) / metadata queries, chunk deletions, object counts, and doc-name queries.
- [ ] 4.2 Implement unit tests for batch processor in `tests/unit/operators/vectordb/test_pinecone_batch_processor.py` (testing metadata type stripping, nested serialization, batching limits, and error attribution).

## 5. Flow Enrichment and Resource Metadata

- [ ] 5.1 Implement `PineconeResourceMetadata` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/resource_metadata.py` for live index introspection (`available_resources`, `selected_resource_schema`, `stored_resource_metadata`, `is_docpipe_supported_resource`, `feature_mappings`).
- [ ] 5.2 Update `VectorDBMetadataFetcher` in `src/docpipe/core/operators/vectordb/metadata_fetcher.py` to route `pinecone` in `project_mappable_features` and `fetch_metadata`.
- [ ] 5.3 Implement unit tests in `tests/unit/operators/vectordb/test_pinecone_resource_metadata.py`.

## 6. Adapter, Factory Registration, and Operator Integration

- [ ] 6.1 Implement `PineconeAdapter` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/adapter.py` conforming to `VectorStorePort` and registered via `@register_vector_store`. Implement Vault placeholder deferral during flow validation and non-applicable feature warnings (ACL `allowed_users` and `schema_template_path`).
- [ ] 6.2 Register `pinecone` lazily in `src/docpipe/core/operators/vectordb/vectordb_operator.py` via `VectorStoreFactory.register_lazy()`.
- [ ] 6.3 Expose Pinecone provider schema in `VectorDBOperator._get_vectordb_provider_schemas()` and secret fields in `VectorDBOperator._get_secret_fields_by_provider()`.
- [ ] 6.4 Update `VectorDBOperator.get_metadata()` description and valid values to include `pinecone`.
- [ ] 6.5 Implement unit tests in `tests/unit/operators/vectordb/test_pinecone_adapter.py`.

## 7. Sample Flow and Documentation

- [ ] 7.1 Create sample flow `sample_flows/vectordb/pinecone_integration.json`.
- [ ] 7.2 Update `docs/reference/OPERATORS.md` and `docs/operators/vectordb/vectordb_readme.md` with Pinecone configuration options, parameters, and troubleshooting.
- [ ] 7.3 Implement sample flow validation test in `tests/unit/operators/vectordb/test_pinecone_sample_flow.py`.
