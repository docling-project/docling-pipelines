# Proposal

## Why

PostgreSQL storage backends are registered inconsistently across services. Job Management and Incremental Metadata register `"postgresql"`, while Asset Repositories, Table Storage and the ededup store use `"postgres"`. A configuration that uses the other spelling fails to resolve.

PostgreSQL connection settings were also read from several places: a nested `postgres:` key, the root of the storage config, a sibling `job_management.postgres` section, and `DOCPIPE_POSTGRES_*` environment variables. Each service applied its own precedence. `JsonJobStatsStore` writes run directories directly under an explicit `base_dir`, while its unconfigured default is `<data>/job_stats/`. The two layouts disagree.

This change is independent of the `central-config-loader` change, which owns the config file reader and the `global_storage` precedence rules. It normalizes backend names, the connection-setting shape and source, and the job stats directory layout.

## What Changes

- **Backend name normalization**: `"postgres"` is the only canonical name, matched case-insensitively. Every storage factory that supports PostgreSQL rejects `"postgresql"`: `JobManagementFactory`, `IncrementalMetadataFactory`, `AssetRepositoryFactory`, `StorageFactory.create_table_storage`, the ededup storage factory and `EntityStoreOperator`.
- **Flat connection settings only**: `get_postgres_connection_string`, `create_postgres_engine` and `get_shared_postgres_engine` in `src/docpipe/storage/postgres/connection.py` read `host`, `port`, `database` (or `db`), `user`, `password`, `pool_size`, `max_overflow` and `pool_timeout` from the root of the storage `config`. A nested `postgres` mapping is not read. A missing, `null` or empty value counts as not set and uses a built-in default. The password has no default.
- **Config file only**: No `DOCPIPE_POSTGRES_*`, `DOCPIPE_INCREMENTAL_POSTGRES_SCHEMA`, `DOCPIPE_JOB_STATS_BASE_DIR`, `DOCPIPE_STORAGE_BACKEND`, `DOCPIPE_FRAMEWORK_TYPE`, `<ASSET>_REPOSITORY_TYPE` or `<ASSET>_REPOSITORY_BASE_DIR` variable is read. `JobManagementFactory.resolve_worker_env()` forwards only `DOCPIPE_ENABLE_CUSTOM_OPERATORS`; workers read the same config file through `DOCPIPE_CONFIG_PATH`.
- **Schema scoping**: `schema` is read from the root of the storage `config` by the incremental metadata store, the ededup store and the asset repositories. The job stats store always uses `docpipe_oss`.
- **`job_management.postgres` removed**: `JobManagementFactory.create_default_factory` builds its configuration from `job_management.storage.config`, `framework_config` and `framework.config` only. `job_management.postgres` is not merged.
- **Entity store**: `EntityStoreOperator` takes its PostgreSQL settings from `global_storage.config` and rejects connection settings in the operator configuration.
- **Job stats directory layout**: `JsonJobStatsStore` appends `job_stats` to an explicit `base_dir` unless the path already ends in `job_stats`. Run directories are then always `<base_dir>/job_stats/<job_run_id>/`. The store warns at startup when run directories remain in the old location.
- **Directory resolution**: The factories for the filesystem incremental metadata store, the job run report content storage, the project repository and the DuckDB job stats store resolve a relative configured directory to an absolute path and create it.

## Breaking Changes

- **BREAKING (connection settings)**: A nested `postgres` mapping, `job_management.postgres` and every `DOCPIPE_POSTGRES_*` variable are no longer read. Operators must move the values into the flat `config` block of the matching storage section (`job_management`, `incremental_metadata`, `global_storage`, asset repositories).
- **BREAKING (backend name)**: `"postgresql"` is no longer accepted by the job management, incremental metadata, asset repository, table storage, ededup and entity store configuration. Use `"postgres"`.
- **BREAKING (environment overrides)**: `DOCPIPE_STORAGE_BACKEND`, `DOCPIPE_FRAMEWORK_TYPE`, `DOCPIPE_JOB_STATS_BASE_DIR`, `DOCPIPE_POSTGRES_SCHEMA`, `DOCPIPE_INCREMENTAL_POSTGRES_SCHEMA`, `DOCUMENTSET_REPOSITORY_TYPE` and `DOCUMENTLIBRARY_REPOSITORY_TYPE` are no longer read or forwarded to workers.
- **BREAKING (on-disk layout)**: The filesystem job stats store always appends `job_stats` to explicit base directories that do not already end in `job_stats`. Existing run directories located directly at `<base_dir>/<job_run_id>/` are no longer listed or read by the store. Setting `base_dir: <base_dir>/job_stats` does not keep existing runs readable without moving files. Operators upgrading must move existing run directories into the `<base_dir>/job_stats/` subdirectory:

  ```bash
  mkdir -p <base_dir>/job_stats
  for d in <base_dir>/*/; do
    [ -f "${d}job_stats.json" ] && mv "$d" <base_dir>/job_stats/
  done
  ```

  Only directories that contain a `job_stats.json` file are run directories, so unrelated directories under `<base_dir>` are left in place. The store logs a warning at startup when it finds run directories in the old location.

## Non-goals

- Changing the config file reader or the `global_storage` fallback rules (owned by `central-config-loader`), except that `backend/config-loader` no longer describes worker environment propagation of storage settings.
- Changing database table definitions or migration contents. Migrations now use the fixed schema `docpipe_oss`.
- Changing ededup, entity-store, or asset-repository behavior beyond the settings and name rules above.
- Changing frontend UI components or REST API routes.

## Capabilities

### New Capabilities
- `backend/postgres-storage-normalization`: Canonical PostgreSQL backend naming, flat config-file-only connection settings, scoped schema keys, and a deterministic job stats directory layout.

### Modified Capabilities
- `backend/config-loader`: Worker propagation no longer writes storage settings, and `job_management.postgres` is no longer merged into the job management configuration.

## Impact

- **Affected Layer**: Backend-only.
- **Shared connection code**: `src/docpipe/storage/postgres/connection.py`, `src/docpipe/storage/postgres/postgres_table_storage.py`, `src/docpipe/storage/factory.py`
- **Factories and backend names**:
  - `src/docpipe/core/job_management/adapters/config/job_management_factory.py`
  - `src/docpipe/core/incremental_metadata/adapters/config/incremental_metadata_factory.py`
  - `src/docpipe/core/assets/common/factories/asset_repository_factory.py`
  - `src/docpipe/core/operators/quality/ededup_storage/factory.py`
  - `src/docpipe/core/operators/storage/entity_store_operator.py`
- **Stores and migrations**: PostgreSQL job stats, incremental metadata, ededup and asset adapters; Alembic `env.py` and the three job stats migrations (fixed schema, no environment reads).
- **Job stats layout and directory creation**: `json_job_stats_store.py`, `report_storage_factory.py`, `project_repository_factory.py`
- **Configuration and documentation**: `docling-pipelines-config.yaml`, `docling-pipelines-config.yaml.example`, `docs/reference/GLOBAL_CONFIG.md`, `docs/guides/ADVANCED_CONFIGURATION.md` (Breaking Changes section), `docs/integrations/prefect/DISTRIBUTED_EXECUTION_GUIDE.md`, `docs/operators/storage/entity_store_operator_readme.md`
- **Tests**: Unit tests under `tests/unit/storage/`, `tests/unit/core/job_management/`, `tests/unit/core/incremental_metadata/`, `tests/unit/core/assets/`, `tests/unit/operators/`; the existing `tests/integration/test_ededup_postgres.py` runs unchanged.
