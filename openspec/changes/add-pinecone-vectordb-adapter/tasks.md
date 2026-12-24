# Tasks

## 1. Dependencies and Constants

- [x] 1.1 Add the `pinecone` extra to `pyproject.toml` under `[project.optional-dependencies]`, exact-pinned with `==` to the latest stable, actively maintained release `>=5.0.0` (matching the existing `confluent-kafka`, `openlineage-python`, and `presidio-analyzer` extras), run `uv lock` to regenerate `uv.lock`, then `uv pip install -e ".[dev]"` to sync the virtual environment. Commit `pyproject.toml` and `uv.lock` together.
- [x] 1.2 Add Pinecone constants in `src/docpipe/core/constants/operator_constants.py` under `OperatorConstants.VectorDB`: `PINECONE = "pinecone"`, `CLOUD`, `REGION`, `SPEC_TYPE`, `ENVIRONMENT`, `POD_TYPE`, `REPLICAS`, `PODS`, `HOST`, `INDEX_READY_TIMEOUT`.

## 2. Configuration Model and Client

- [x] 2.1 Implement `PineconeConfig` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/config.py` with Pydantic validation, secret fields, and environment reference resolution. Include `environment` (pod only) and these validators (modelled on `WeaviateConfig._validate_collection_name` / `_validate_cross_field`): `index_name` matches `^[a-z0-9-]+$` and is at most 45 characters; `environment` and `pod_type` are required when `spec_type="pod"` and `host` is not set; serverless-only (`cloud`, `region`) and pod-only (`environment`, `pod_type`, `replicas`, `pods`) fields are ignored when they do not apply; `host` must not be `http://`. **Ensure `config.py` does not import `pinecone` at module level** so lazy loading and metadata inspection work without `pinecone` installed.
- [x] 2.2 Implement `PineconeClient` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/client.py` with SDK connection management, graceful closure, and a Pinecone-local `redact_secrets(*, text, secrets)` helper (same signature and semantics as the Weaviate adapter-local helper; no shared extraction in this change).
- [x] 2.3 Implement unit tests for configuration and client in `tests/unit/operators/vectordb/test_pinecone_config.py` and `tests/unit/operators/vectordb/test_pinecone_client.py` (with mocked Pinecone SDK): index-name format, pod `environment`/`pod_type` requirement, ignored non-applicable fields, `http://` host rejection, metadata schema without `pinecone` installed, and secret redaction.

## 3. Index Management and Schema Validation

- [x] 3.1 Implement `PineconeIndexManager` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/index_manager.py` for index creation (`ServerlessSpec` / `PodSpec(environment, pod_type, pods, replicas)`), asynchronous readiness polling with exponential backoff / timeout, existence checking, and dimension/metric validation. Implement direct-`host` mode: open `pc.Index(host=host)`, bypass `has_index`, `create_index`, and `describe_index`, treat the index as existing, validate dimension via `describe_index_stats().dimension`, and warn that the metric cannot be validated. Enforce keyword-only arguments for multi-parameter methods.
- [x] 3.2 Implement unit tests for index management in `tests/unit/operators/vectordb/test_pinecone_index_manager.py` (covering asynchronous readiness polling, dimension mismatch, serverless and pod creation, and direct-host mode asserting no control-plane calls).

## 4. Batch Processing, Upserts, and Deletions

- [x] 4.1 Implement `PineconeBatchProcessor` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/batch_processor.py` for chunk preparation, positional PK generation via `generate_positional_pk` (`{sha3_512(file_id)}_chunk_{chunk_index}`), strict metadata serialization conforming to Pinecone types (pruning `None`, serializing nested objects to JSON strings), batch upserting, and the OpenSearch/Weaviate-standard failed-item shape (`{"index": {"_id": chunk_pk, "error": {"reason": ...}}}`). Enforce the 40 KB metadata limit per chunk (reject that chunk pre-upsert into `failed_items`, no truncation) and byte-aware batch splitting bounded by both `batch_size` and the 2 MB request limit.
- [x] 4.2 Implement stale chunk lookup in `PineconeBatchProcessor.get_chunk_ids_for_documents` keyed by `file_ids` (the mapped `id` feature, not `doc_id_hash`): `index.list(prefix="{sha3_512(file_id)}_chunk_")` on serverless indexes; on pod indexes a dummy non-zero-vector `index.query` with `top_k=10_000` and a metadata filter on the column mapped from the `id` feature, with a truncation warning at 10,000 matches. Implement `delete_documents_by_ids` in batches of 500, `query_by_doc_names` (dummy-vector metadata filter on the `name` feature column, `top_k=10_000`, truncation warning), and `get_document_count` returning the configured namespace's `vector_count` from `describe_index_stats()` (`0` if absent).
- [x] 4.3 Implement unit tests for the batch processor in `tests/unit/operators/vectordb/test_pinecone_batch_processor.py` (metadata type stripping, nested serialization, over-40 KB per-chunk rejection while siblings are upserted, 2 MB byte-aware batch splitting, error attribution, serverless list path, pod query path with custom `id` mapping, no use of `index.list` on pod indexes, top_k truncation warning, delete batching, and namespace-scoped count).

## 5. Flow Enrichment and Resource Metadata

- [x] 5.1 Implement `PineconeResourceMetadata` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/resource_metadata.py` for live index introspection (`available_resources`, `selected_resource_schema`, `stored_resource_metadata` including `vector_similarity`, `dimension_size`, and `index_type: null`, `is_docpipe_supported_resource`, `feature_mappings`), an empty fallback when Pinecone is unreachable, and tolerance of absent/empty/null/blank `provider_config` without opening a connection.
- [x] 5.2 Implement `PineconeResourceMetadata.project_mappable_features(*, available_features, operator_config=None)` as a pure static projection (no I/O, no credential resolution) that returns a copy of `available_features` with `vector_sparse` features removed, like `WeaviateResourceMetadata.project_mappable_features`. Update `VectorDBMetadataFetcher` in `src/docpipe/core/operators/vectordb/metadata_fetcher.py` to route `pinecone` in `project_mappable_features` and `fetch_metadata`.
- [x] 5.3 Implement unit tests in `tests/unit/operators/vectordb/test_pinecone_resource_metadata.py` (enrichment, normalized `stored_resource_metadata`, sparse feature projection, unreachable-store fallback, blank `provider_config`).

## 6. Adapter, Factory Registration, and Operator Integration

- [x] 6.1 Implement `PineconeAdapter` in `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/adapter.py` conforming to `VectorStorePort` and registered via `@register_vector_store`. Implement Vault placeholder deferral during flow validation and non-applicable feature warnings (ACL `allowed_users` and `schema_template_path`).
- [x] 6.2 In `PineconeAdapter`, reject unsupported upstream vector modes with `DocpipeException(status_code=400, error_code=OPERATOR_CONFIGURATION_INVALID)`: override `validate_vector_feature_types(*, feature_types)` to reject `vector_binary` features (as `WeaviateAdapter` does); report `add_sparse_vector=True` and more than one dense vector column via `validate_configuration(*, errors, warnings)`, with a safety-net raise in `create_index` / `validate_existing_schema` for runs that skip validation; report a missing `id` feature mapping as an error for `spec_type="pod"`.
- [x] 6.3 Register `pinecone` lazily in `src/docpipe/core/operators/vectordb/vectordb_operator.py` via `VectorStoreFactory.register_lazy()`.
- [x] 6.4 Expose Pinecone provider schema (all `PineconeConfig` fields including `host`, `environment`, `replicas`, `pods`) in `VectorDBOperator._get_vectordb_provider_schemas()` and secret fields in `VectorDBOperator._get_secret_fields_by_provider()`.
- [x] 6.5 Update `VectorDBOperator.get_metadata()` description and valid values to include `pinecone`.
- [x] 6.6 Implement unit tests in `tests/unit/operators/vectordb/test_pinecone_adapter.py` (including `vector_binary` rejection, `add_sparse_vector` rejection, multiple dense column rejection, pod without `id` mapping, and non-applicable feature warnings).

## 7. Sample Flow and Documentation

- [x] 7.1 Create sample flow `sample_flows/vectordb/pinecone_integration.json`.
- [x] 7.2 Update `docs/reference/OPERATORS.md` and `docs/operators/vectordb/vectordb_readme.md` with Pinecone configuration options, parameters (including `environment`, `host`, and direct-host behavior), unsupported modes, metadata/request size limits, pod-vs-serverless stale chunk lookup, and troubleshooting.
- [x] 7.3 Implement sample flow validation test in `tests/unit/operators/vectordb/test_pinecone_sample_flow.py`.
