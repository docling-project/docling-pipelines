# Tasks: Node-Level Failure Resumption with Deferred Execution Tracking

## 1. Constants, Models, and Storage Schema Updates

- [x] 1.1 [backend] Add `DEFERRED_EXECUTION_DOCS` and `DEFERRED_EXECUTION_DOCS_COUNT` to `Metrics.External` and `MAX_RETRY_ATTEMPTS` to `DocpipeConstants` in `src/docpipe/core/constants/constants.py`. Verify with `pytest tests/unit/core/constants/`.
- [x] 1.2 [backend] Add `deferred_execution_docs` list field to `NodeStats` domain model in `src/docpipe/core/job_management/domain/models/node_stats.py`.
- [x] 1.3 [backend] Update DuckDB, PostgreSQL, and JSON storage adapters in `src/docpipe/core/job_management/adapters/stores/` to serialize and deserialize `deferred_execution_docs`. Verify with `pytest tests/unit/core/job_management/`.

## 2. Resumption Service & Stored Node Output

- [x] 2.1 [backend] Create `ResumptionPlan` domain model in `src/docpipe/core/orchestration/models/resumption_plan.py` to hold per-node deferred document injection descriptors.
- [x] 2.2 [backend] Implement `ResumptionService` in `src/docpipe/core/orchestration/application/services/resumption_service.py` to query past failures and saved `modification_time` from the per-document `ResumptionRecord` (kept in a `KeyValueStoragePort` under `<job_id>/resumption`, not in `JobStatsStore`), check `max_retry_attempts` (allowing `max_retry_attempts + 1` total attempts), and locate the upstream node output saved for the failing `job_run_id`. Failure records hold `job_run_id`, per-node failure entries and the original error message, but no checkpoint data.
- [x] 2.3 [backend] Add unit tests for `ResumptionService` in `tests/unit/core/orchestration/test_resumption_service.py` covering retry thresholds, multi-node failures, error message persistence and missing stored output fallbacks. Verify with `pytest tests/unit/core/orchestration/test_resumption_service.py`.

## 3. Ingest Source & Unified Batching

- [x] 3.1 [backend] Update `IngestSourceOperator` in `src/docpipe/core/operators/ingest/ingest_source.py` to save `modification_time` on failure, compare source file `modified_time` against saved `modification_time`, emit `deferred_execution_docs`, and calculate total `documents_in_scope = fresh + deferred + failed + skipped`.
- [x] 3.2 [backend] Update `BatchManager` in `src/docpipe/core/orchestration/batch_manager.py` to distribute deferred document metadata alongside fresh documents across micro-batches.
- [x] 3.3 [backend] Add unit tests for `IngestSourceOperator` deferred doc emission in `tests/unit/operators/ingest/test_ingest_source_resumption.py`. Verify with `pytest tests/unit/operators/ingest/test_ingest_source_resumption.py`.

## 4. Operator Executor Injection & Deferred Accounting

- [x] 4.1 [backend] Update `AbstractOperatorExecutor` in `src/docpipe/core/orchestration/abstract_operator_executor.py` to read the rows of resumed documents from the stored output of the predecessor node and concatenate them with input tables when the current node is the resumption target.
- [x] 4.2 [backend] Update `AbstractOperatorExecutor` to remove resumed documents from `deferred_execution_docs` upon injection and carry forward remaining deferred documents in node metadata.
- [x] 4.3 [backend] Update `NodeStatsAggregator` and `BatchAggregator` in `src/docpipe/core/job_management/application/` to aggregate `deferred_execution_docs` and enforce the consistency equation `total_docs = processed + deferred + failed + skipped`.

## 5. Exhausted Retries Persistence & Report Generation

- [x] 5.1 [backend] Update `ResumptionService` and `IncrementalUpdateService` to persist metadata records for retry-exhausted documents to `IncrementalMetadataStore` preventing automated re-execution.
- [x] 5.2 [backend] Update `JobReportGenerator` in `src/docpipe/core/job_management/application/services/report_generator.py` to format retry-exhausted documents with status `Failed` and reason indicating maximum retries were exhausted. Verify with `pytest tests/unit/core/job_management/test_report_generator.py`.

## 6. End-to-End Flow Execution & Integration Testing

- [x] 6.1 [backend] Wire `ResumptionService` into `FlowExecutor` / `AbstractOrchestrator` execution lifecycle in `src/docpipe/core/orchestration/abstract_orchestrator.py`.
- [x] 6.2 [backend] Add integration test in `tests/integration/orchestration/test_node_level_resumption.py` verifying that a failed document is resumed at the failed node on a second run, that the record keeps `job_run_id` and the original error, and that retries are exhausted after `max_retry_attempts`.
- [x] 6.3 [backend] Run the resumption tests and linters on the changed files (`pytest tests/unit/core/orchestration tests/unit/operators/ingest/test_ingest_source_resumption.py tests/integration/orchestration/test_node_level_resumption.py`, `ruff check`, `ruff format --check`).

## 7. Review Follow-up: Batch-Aware Output Lookup and Configuration Docs

- [x] 7.1 [backend] Add `batch_num` to `FailedNode` and `DeferredRecord` in `src/docpipe/core/orchestration/models/resumption_plan.py`; record it in `ResumptionService.record_failure` (kept from the first failure at a node), copy it in `to_deferred_records`, and pass the executor's `BATCH_NUM` from `AbstractOperatorExecutor`.
- [x] 7.2 [backend] Make the saved-output lookup batch-aware: add `batch_num` to `NodeOutputTableName`, group `inject_saved_rows` entries by batch number, and build `<node>_<index>[/<batch_num>]` in `src/docpipe/core/orchestration/adapters/resumption_factory.py`. Verify with `pytest tests/unit/core/orchestration/test_resumption_service.py tests/unit/core/orchestration/test_executor_resumption.py`.
- [x] 7.3 [backend] Document the configuration: update `max_retry_attempts` and `data_storage_type` in `docs/reference/GLOBAL_CONFIG.md` and `src/docpipe/core/orchestration/global_config_metadata.py` (resumption inactive for `memory` or unset storage, and `batch_num`).

## 8. Opt-in Default

- [x] 8.1 [backend] Make resumption opt-in: default `enable_failed_doc_resumption` to `false` in `is_resumption_enabled` (`resumption_factory.py`) and `global_config_metadata.py`, and stop injecting `True` in `docpipe_cli.py`, `docpipe_flow_manager.py` and `job_management_service.py`.
- [x] 8.2 [backend] Update `docs/reference/GLOBAL_CONFIG.md` and adjust the unit tests (`test_docpipe_cli.py`, `test_docpipe_flow_manager.py`, `test_job_management_service.py`, `test_job_management_service_with_tracker.py`, `test_resumption_service.py`) to the new default. Verify with `pytest`.

## 9. Configurable Repositories and Batched Record Access

- [x] 9.1 [backend] Introduce `ResumptionFactory` in `src/docpipe/core/orchestration/adapters/resumption_factory.py` with record/table repository registries, `@register_resumption_record_repository` / `@register_resumption_table_repository` decorators and `STORE_BACKEND` on `KeyValueFileSystemStorage` and `TableFileSystemStorage`; read the repository `type`/`config` from the new `resumption` section of `docling-pipelines-config.yaml` (`DocpipeConfigKeys.RESUMPTION`, `RECORD_REPOSITORY`, `TABLE_REPOSITORY`); reject `table_repository.config.base_dir`. Keep the module-level `create_resumption_service` wrapper. Verify with `pytest tests/unit/core/orchestration/test_resumption_factory.py`.
- [x] 9.2 [backend] Create the `ResumptionService` once per node in `AbstractOrchestrator`, pass it as `resumption_service` (added to `SHARED_CONFIG_KEYS`), and reuse it in `AbstractOperatorExecutor` (`_resumption_service`), `PythonOperatorExecutor` and `IngestSourceOperator` instead of calling the factory per call.
- [x] 9.3 [backend] Add `get_records` to `KeyValueStoragePort` (default loop), `KeyValueFileSystemStorage` and `DuckDBKeyValueStorage` (single `IN` query). Verify with `pytest tests/unit/storage/test_key_value_storage_port.py tests/unit/storage/test_duckdb_key_value_storage.py tests/unit/storage/test_file_system_storage.py`.
- [x] 9.4 [backend] Replace `ResumptionService.record_failure` with `record_failures` (batch) and add `classify_batch`; use the batched lookup in `discard_all_for_ids` and `clear_node_success`; update `AbstractOperatorExecutor` to call `record_failures` once per node execution.
- [x] 9.5 [backend] Split `IngestSourceOperator.process_document` into `_prepare_document` / `_finalize_candidates` so one resumption lookup serves a group of documents, limited to the candidates needed for `max_limit`. Verify with `pytest tests/unit/operators/ingest/`.
- [x] 9.6 [backend] Update the unit tests (`test_resumption_service.py`, `test_executor_resumption.py`, `test_ingest_source*.py`, `ingest_helpers.py`) to the batched API.
- [x] 9.7 [backend] Build the reader's root and table names with the writer's `DataAccessUtils` logic (`node_output_subfolder`, `custom_intermediate_output_folder`, `intermediate_output_root`, `node_output_table_name`), so a custom `data_local_config.output_folder` keeps working, and document that `table_repository.type` must match how node outputs are written. Add a save-through-executor and read-back test in `test_resumption_factory.py`. Verify with `pytest tests/unit/core/orchestration/test_resumption_factory.py`.
