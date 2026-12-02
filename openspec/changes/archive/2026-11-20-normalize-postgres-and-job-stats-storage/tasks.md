# Tasks

## 1. Connection and Job Stats Layout

- [x] 1.1 [backend] Rewrite `src/docpipe/storage/postgres/connection.py` to read flat connection keys from the root of the storage `config` with built-in defaults, no nested `postgres` mapping and no environment variables. An empty string or `None` counts as not set; the password has no default. `get_shared_postgres_engine` takes the whole storage config. Verify with `pytest tests/unit/storage/`.
- [x] 1.2 [backend] Update `JsonJobStatsStore.__init__` in `src/docpipe/core/job_management/adapters/stores/json/json_job_stats_store.py` to append `job_stats` to an explicit `base_dir` unless it already ends with `job_stats`, and to warn when run directories exist in the old location. Verify with `pytest tests/unit/core/job_management/adapters/stores/test_json_job_stats_store.py`.
- [x] 1.3 [backend] In `JobManagementFactory`, resolve a relative `base_dir` to an absolute path, apply the `job_stats` rule, create the directory, and stop reading `DOCPIPE_JOB_STATS_BASE_DIR`. Remove `_resolve_filesystem_base_dir`. Verify with `pytest tests/unit/core/job_management/adapters/config/test_job_management_factory.py`.
- [x] 1.4 [backend] Give every caller the whole storage `config`: `PostgresIncrementalMetadataStore`, `PostgresEdedupStore`, `PostgresStorageUtils.get_engine` (remove `get_postgres_section`), `StorageFactory`/`PostgresTableStorage`, and `JobManagementFactory`. Read `schema` from the root of the config, with an empty value counting as not set. Verify with `pytest tests/unit/core/incremental_metadata/ tests/unit/operators/ededup/ tests/unit/core/assets/ tests/unit/storage/ tests/unit/core/job_management/adapters/config/`.
- [x] 1.5 [backend] Fix the job stats schema to `docpipe_oss` in `models.py` and the three migrations; make Alembic `env.py` use the URL on the Alembic config or `DocpipeConfigLoader.get_storage(key="job_management")`. Remove the unused `DOCPIPE_POSTGRES_*`, `DOCPIPE_STORAGE_BACKEND`, `DOCPIPE_FRAMEWORK_TYPE` and `DOCPIPE_JOB_STATS_BASE_DIR` constants. Verify with `pytest tests/unit/core/job_management/`.
- [x] 1.6 [backend] Make `resolve_worker_env()` forward only `DOCPIPE_ENABLE_CUSTOM_OPERATORS`; stop reading `<ASSET>_REPOSITORY_TYPE` and `<ASSET>_REPOSITORY_BASE_DIR` in `AssetRepositoryFactory`; stop reading `DOCPIPE_STORAGE_BACKEND` in `EventStreamingFactory`. Verify with `pytest tests/unit/core/job_management/adapters/config/ tests/unit/core/assets/common/factories/ tests/unit/core/orchestration/`.

## 2. Backend Names

- [x] 2.1 [backend] Make `JobManagementFactory` (`StorageBackend.POSTGRES = "postgres"`) and `IncrementalMetadataFactory` match the backend name case-insensitively and reject `"postgresql"`. Register the incremental metadata store as `"postgres"` only. Verify with `pytest tests/unit/core/job_management/adapters/config/ tests/unit/core/incremental_metadata/`.
- [x] 2.2 [backend] Keep `AssetRepositoryFactory` and `StorageFactory.create_table_storage` on `"postgres"` only, matched case-insensitively for repositories. Verify with `pytest tests/unit/core/assets/common/factories/test_asset_repository_factory.py tests/unit/storage/`.
- [x] 2.3 [backend] Match `"postgres"` case-insensitively and reject `"postgresql"` in `ededup_storage/factory.py` (a custom provider registered under `"postgresql"` still wins) and in `EntityStoreOperator`. Verify with `pytest tests/unit/operators/ededup/ tests/unit/operators/storage/`.
- [x] 2.4 [backend] Remove `job_management.postgres` from `JobManagementFactory.create_default_factory`. Verify with `pytest tests/unit/core/job_management/adapters/config/`.
- [x] 2.5 [backend] Make `EntityStoreOperator` read PostgreSQL settings from `global_storage.config` and reject connection settings in the operator configuration. Verify with `pytest tests/unit/operators/storage/test_entity_store_operator.py`.

## 3. Directory Resolution

- [x] 3.1 [backend] Resolve relative directories to absolute paths and create them in the incremental metadata factory (filesystem), `ContentStorageFactory`, `ProjectRepositoryFactory` and the DuckDB branch of `JobManagementFactory`. Verify with `pytest tests/unit/core/incremental_metadata/ tests/unit/core/job_management/ tests/unit/core/projects/`.

## 4. Existing Tests

- [x] 4.1 [backend] Update existing unit tests to the flat, config-file-only behavior (connection settings, backend names, worker environment, `job_stats` layout, schema scoping). No new test suites. Verify with `pytest tests/unit/`.
- [x] 4.2 [backend] Confirm `tests/integration/test_ededup_postgres.py` still passes. Use existing tests only.

## 5. Configuration and Documentation

- [x] 5.1 [backend] Update `docling-pipelines-config.yaml` and `docling-pipelines-config.yaml.example` to the flat PostgreSQL form, the `"postgres"` name and the `job_stats` suffix rule. Verify with `python -c "import yaml; yaml.safe_load(open('docling-pipelines-config.yaml'))"`.
- [x] 5.2 [backend] Update `docs/reference/GLOBAL_CONFIG.md`, `docs/integrations/prefect/DISTRIBUTED_EXECUTION_GUIDE.md` and `docs/operators/storage/entity_store_operator_readme.md`, and add a Breaking Changes section to `docs/guides/ADVANCED_CONFIGURATION.md` with the removed variables, keys and the `job_stats` migration commands.

## 6. Validation

- [x] 6.1 [backend] Run `openspec validate normalize-postgres-and-job-stats-storage --strict`.
- [x] 6.2 [backend] Run the existing test suites listed above with the project virtual environment, following the project-python-tests skill.
