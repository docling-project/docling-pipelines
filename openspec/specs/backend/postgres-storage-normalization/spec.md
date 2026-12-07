# backend/postgres-storage-normalization Specification

## Purpose

The postgres-storage-normalization capability defines how PostgreSQL storage backends are named, how their connection settings are shaped and sourced, and where filesystem job stats are laid out. It does not define config file loading or `global_storage` precedence, which belong to `backend/config-loader`.

## Requirements

### Requirement: Canonical PostgreSQL backend name
Every storage factory that supports PostgreSQL SHALL accept `"postgres"` as the backend name and SHALL match it case-insensitively. `"postgresql"` SHALL NOT be accepted as an alias by `JobManagementFactory`, `IncrementalMetadataFactory`, `AssetRepositoryFactory`, `StorageFactory.create_table_storage`, the ededup storage factory or `EntityStoreOperator`.

#### Scenario: Canonical name in any case
- **WHEN** a job management, incremental metadata or asset repository storage block sets `type` to `"postgres"`, `"POSTGRES"` or `"Postgres"`
- **THEN** the PostgreSQL adapter for that service is created

#### Scenario: Alias rejected
- **WHEN** a job management, incremental metadata, asset repository, ededup or entity store configuration, or `StorageFactory.create_table_storage`, receives `"postgresql"`
- **THEN** the value is rejected with an error that lists the supported types

#### Scenario: Registered custom ededup provider keeps its own name
- **WHEN** a custom ededup provider is registered under `"postgresql"` and the factory is created with `"postgresql"`
- **THEN** the factory keeps `"postgresql"` as its backend and `get_store()` returns the custom provider, not the built-in PostgreSQL store

### Requirement: Flat PostgreSQL connection settings
Connection settings (`host`, `port`, `database`, `user`, `password`, `pool_size`, `max_overflow`, `pool_timeout`) SHALL be read from the root of the storage `config`. A nested `postgres` mapping inside the storage `config` SHALL NOT be read. `database` MAY also be given as `db`.

#### Scenario: Flat settings
- **WHEN** `config` sets `host`, `user` and `password` at its root
- **THEN** the connection string and engine use those values

#### Scenario: Nested mapping is ignored
- **WHEN** `config` sets `host` only under a nested `postgres` key
- **THEN** that nested value is not used

### Requirement: Connection setting defaults
A missing, `null` or empty-string connection setting SHALL count as not set and SHALL use the built-in default: host `localhost`, port `5432`, database `docpipe`, user `docpipe_user`, `pool_size` 5, `max_overflow` 10, `pool_timeout` 30. The password has no default; when it is not set, no connection string SHALL be built.

#### Scenario: Unset values use defaults
- **WHEN** `config` sets only `password`
- **THEN** the connection uses host `localhost`, port `5432`, database `docpipe` and user `docpipe_user`

#### Scenario: Empty value counts as not set
- **WHEN** `config` sets `host` to an empty string or `null`
- **THEN** the connection uses the default host

#### Scenario: Missing password
- **WHEN** `config` has no `password`, or an empty one
- **THEN** no connection string is built and the component reports that the PostgreSQL connection is not configured

### Requirement: Connection settings come from the config file only
No `DOCPIPE_POSTGRES_*` environment variable SHALL be read for PostgreSQL connection settings or the job stats schema. `DOCPIPE_INCREMENTAL_POSTGRES_SCHEMA`, `DOCPIPE_JOB_STATS_BASE_DIR`, `<ASSET>_REPOSITORY_TYPE` and `<ASSET>_REPOSITORY_BASE_DIR` SHALL NOT be read either. Workers read the same config file through `DOCPIPE_CONFIG_PATH`.

#### Scenario: Environment variable has no effect
- **WHEN** `config` sets `host: yaml-db` and `DOCPIPE_POSTGRES_HOST=env-db` is set
- **THEN** the connection uses host `yaml-db`

#### Scenario: Password only in the environment
- **WHEN** `config` sets no `password` and `DOCPIPE_POSTGRES_PASSWORD` is set
- **THEN** no connection string is built

#### Scenario: Asset repository type from the config only
- **WHEN** `FLOW_REPOSITORY_TYPE` is set and `assets_management.flow_repository.type` is `local`
- **THEN** the flow repository type is `local`

### Requirement: Worker environment carries no storage settings
`JobManagementFactory.resolve_worker_env()` SHALL NOT forward connection settings, `base_dir`, the storage backend or the framework type to workers. It SHALL forward only `DOCPIPE_ENABLE_CUSTOM_OPERATORS`, and only when that variable is set.

#### Scenario: Worker environment carries no storage settings
- **WHEN** `resolve_worker_env()` runs for a PostgreSQL or filesystem job management backend
- **THEN** the result contains no `DOCPIPE_POSTGRES_*`, `DOCPIPE_JOB_STATS_BASE_DIR`, `DOCPIPE_STORAGE_BACKEND` or `DOCPIPE_FRAMEWORK_TYPE` entry

### Requirement: Schema key is scoped to the stores that read it
The `schema` key SHALL be read from the root of the storage `config`, with an empty or `null` value counting as not set, only by the incremental metadata store (default `incremental_metadata`), the ededup store (default `ededup_registry`) and the asset repositories (default `docpipe_assets`). The job stats store SHALL always use the schema `docpipe_oss`, and its migrations SHALL create tables in that schema. The value validated for the asset repositories SHALL be the value used.

#### Scenario: Schema from the root of the config
- **WHEN** `config` sets `schema: custom_schema` for the incremental metadata store, the ededup store or an asset repository
- **THEN** that store uses `custom_schema`

#### Scenario: Empty schema uses the default
- **WHEN** `config` sets `schema` to an empty string
- **THEN** the store uses its default schema

#### Scenario: Invalid asset schema
- **WHEN** an asset repository `config` sets `schema` to a value that is not a lowercase PostgreSQL identifier
- **THEN** validation reports that `schema` must be a lowercase PostgreSQL identifier

#### Scenario: Job stats schema is fixed
- **WHEN** `job_management.storage.config` sets `schema`
- **THEN** the job stats store still uses `docpipe_oss`

### Requirement: Every PostgreSQL caller reads the whole storage config
Every component that builds a PostgreSQL connection SHALL receive the storage `config` itself, with flat keys at its root: the job stats store, the incremental metadata store, the ededup store, the asset repositories, `get_shared_postgres_engine`, and `PostgresTableStorage`. `EntityStoreOperator` SHALL take its PostgreSQL connection settings from `global_storage.config`. The operator configuration SHALL NOT accept connection settings.

#### Scenario: Same flat config in every caller
- **WHEN** `config` is `{host: company-db, user: app, password: example-password}`
- **THEN** each of those components connects to host `company-db` as user `app`

#### Scenario: Entity store connection
- **WHEN** `EntityStoreOperator` uses `data_backend: "postgres"`
- **THEN** it creates its table storage with the settings under `global_storage.config`

#### Scenario: Credentials in the operator configuration
- **WHEN** the `EntityStoreOperator` configuration contains PostgreSQL connection settings
- **THEN** the operator raises an error that names `global_storage.config` as the place to set them

### Requirement: Job management settings come from the storage config only
`JobManagementFactory.create_default_factory()` SHALL build its configuration from `job_management.storage.config`, the `framework_config` mapping and `framework.config` only. `job_management.postgres` SHALL NOT be merged or read. Alembic migrations SHALL use the URL already set on the Alembic config when there is one; otherwise they SHALL build it from the `job_management` storage section, falling back to `global_storage`.

#### Scenario: Legacy postgres section ignored
- **WHEN** `job_management.postgres.host` is `old-db` and `job_management.storage.config.host` is `new-db`
- **THEN** the connection uses `new-db`

#### Scenario: Storage type in any case
- **WHEN** `job_management.storage.type` is `POSTGRES`
- **THEN** the factory selects the PostgreSQL backend and its `storage_backend.value` is `postgres`

### Requirement: Deterministic job stats directory layout
The filesystem job stats store SHALL place job statistics and node run directories under a `job_stats` directory. When an explicit `base_dir` is provided, the store SHALL append `job_stats` unless the path already ends with `job_stats`. `JobManagementFactory` SHALL resolve a relative `base_dir` to an absolute path, apply the same rule, and create the directory. `DOCPIPE_JOB_STATS_BASE_DIR` SHALL NOT be read.

#### Scenario: Configured base directory without job_stats suffix
- **WHEN** `job_management.storage.config.base_dir` is `./data`
- **THEN** job statistics are written to `<absolute ./data>/job_stats/<job_run_id>/job_stats.json`

#### Scenario: Configured base directory already ending in job_stats
- **WHEN** `job_management.storage.config.base_dir` is `./data/job_stats`
- **THEN** job statistics are written to `<absolute ./data>/job_stats/<job_run_id>/job_stats.json` without duplicate nesting

#### Scenario: Environment variable has no effect
- **WHEN** `DOCPIPE_JOB_STATS_BASE_DIR` is `/mnt/stats` and `base_dir` is `./data`
- **THEN** job statistics are written under `./data/job_stats/` and `/mnt/stats` is not created

#### Scenario: No base directory configured
- **WHEN** no `base_dir` is configured
- **THEN** the store uses the default data path with its `job_stats` sub-directory

#### Scenario: Existing runs under the old layout
- **WHEN** run directories that contain `job_stats.json` exist directly under the legacy directory `<base_dir>/<job_run_id>/`
- **THEN** those runs are not listed by the store, a warning logged at startup names the legacy directory, and operators SHALL move them into `<base_dir>/job_stats/` as described in the proposal's Breaking Changes section

### Requirement: Storage directories are resolved and created
The factories for the filesystem incremental metadata store, the job run report content storage, the project repository and the DuckDB job stats store SHALL resolve a relative configured directory (`base_dir`, or `database_path` for DuckDB) to an absolute path and create the directory, or the parent directory of `database_path`, before they create the store. An absolute path SHALL be kept as given.

#### Scenario: Relative base directory
- **WHEN** `incremental_metadata.storage.config.base_dir` is a relative path for the filesystem backend
- **THEN** the store receives the absolute path and the directory exists

#### Scenario: Relative DuckDB path
- **WHEN** `job_management.storage.config.database_path` is relative for the DuckDB backend
- **THEN** its parent directory is created and the store receives the absolute path
