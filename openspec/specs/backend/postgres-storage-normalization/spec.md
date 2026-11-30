# backend/postgres-storage-normalization Specification

## Purpose

The postgres-storage-normalization capability defines how PostgreSQL storage backends are named, how their connection settings are shaped, and where filesystem job stats are laid out. It does not define config file loading or `global_storage` precedence, which belong to `backend/config-loader`.

## Requirements

### Requirement: Canonical PostgreSQL backend name with alias
Every storage factory and operator that supports PostgreSQL SHALL accept `"postgres"` as the canonical backend name and SHALL accept `"postgresql"` as an alias for it. Both names SHALL resolve to the same PostgreSQL adapter without error.

#### Scenario: Canonical name
- **WHEN** a storage block sets `type` to `"postgres"`
- **THEN** the PostgreSQL adapter for that service is created

#### Scenario: Alias name
- **WHEN** a storage block sets `type` to `"postgresql"`
- **THEN** the same PostgreSQL adapter is created as for `"postgres"`

#### Scenario: Ededup and entity store accept both names
- **WHEN** the ededup storage factory or `EntityStoreOperator` receives `"postgres"` or `"postgresql"`
- **THEN** it selects the PostgreSQL backend instead of rejecting the value

#### Scenario: Registered custom ededup provider keeps its own name
- **WHEN** a custom ededup provider is registered under `"postgresql"` and the factory is created with `"postgresql"`
- **THEN** the factory keeps `"postgresql"` as its backend and `get_store()` returns the custom provider, not the built-in PostgreSQL store

#### Scenario: Repository type alias reaches every consumer
- **WHEN** `assets_management.<asset>_repository.type` or `<ASSET>_REPOSITORY_TYPE` is `"postgresql"`
- **THEN** `AssetRepositoryFactory.get_repository_config` returns `"postgres"`, so the metadata repository, the attachment repository and the API dependencies all select PostgreSQL

#### Scenario: Entity store alias passes through the table storage factory
- **WHEN** `EntityStoreOperator` is configured with `data_backend: "postgresql"`
- **THEN** both the operator and `StorageFactory.create_table_storage` accept the name and the PostgreSQL table storage is created

### Requirement: Flat PostgreSQL connection settings
When PostgreSQL is the selected backend, connection settings (`host`, `port`, `database`, `user`, `password`, `pool_size`, `max_overflow`, `pool_timeout`) SHALL be accepted at the root of the storage `config` without a nested `postgres` key. Every setting SHALL treat a missing, `null` or empty-string value as not set.

#### Scenario: Flat settings only
- **WHEN** `config` sets `host`, `user` and `password` at its root and has no `postgres` key
- **THEN** the connection string and engine use those values

#### Scenario: Empty password falls back to the environment
- **WHEN** `config` sets `password` to an empty string and `DOCPIPE_POSTGRES_PASSWORD` is set
- **THEN** the connection uses the environment password

### Requirement: Schema key is scoped to the stores that read it
The `schema` key SHALL be read from the storage `config`, flat or nested with the usual precedence, only by the incremental metadata store, the ededup store and the asset repositories. The job stats store SHALL read `DOCPIPE_POSTGRES_SCHEMA` instead.

#### Scenario: Empty or null nested schema falls through
- **WHEN** `postgres.schema` is `null` or an empty string and `schema` is set at the root
- **THEN** the asset repositories, the incremental metadata store and the ededup store use the root `schema`, and the value that is validated is the value that is used

#### Scenario: Job stats schema is not read from the config
- **WHEN** `config` sets `schema` and `DOCPIPE_POSTGRES_SCHEMA` is unset
- **THEN** the job stats store keeps its default schema, because it reads only `DOCPIPE_POSTGRES_SCHEMA`

### Requirement: Nested PostgreSQL connection settings remain supported
The storage `config` SHALL continue to accept connection settings under a nested `postgres` mapping.

#### Scenario: Nested settings only
- **WHEN** `config` sets connection settings only under `postgres`
- **THEN** the connection string and engine use the nested values as before

### Requirement: Mixed flat and nested precedence
When both a nested `postgres` mapping and root-level connection settings are present, a key defined in the nested mapping SHALL take precedence over the same key at the root. A key defined only at the root SHALL be used. A key that has a `DOCPIPE_POSTGRES_*` environment variable set to a non-empty value SHALL use that value over both the nested and the root key. A key defined in none of these SHALL use its default.

#### Scenario: Nested key overrides root key
- **WHEN** `config` sets `host: db-a` at its root and `postgres.host: db-b`
- **THEN** the connection uses host `db-b`

#### Scenario: Root key fills an undefined nested key
- **WHEN** `config` sets `host: db-a` at its root and `postgres.password: secret`
- **THEN** the connection uses host `db-a` and password `secret`

#### Scenario: Environment value for keys the config leaves out
- **WHEN** neither the root nor the nested mapping sets `port` and `DOCPIPE_POSTGRES_PORT` is set
- **THEN** the connection uses the environment value

#### Scenario: Environment wins over the config
- **WHEN** `config` sets `host: yaml-db` and `DOCPIPE_POSTGRES_HOST=env-db` is set
- **THEN** the connection and the worker environment both use host `env-db`

### Requirement: Mixed settings reach every PostgreSQL caller
Every component that builds a PostgreSQL connection from a storage `config` SHALL apply the mixed flat and nested precedence, including the incremental metadata store, the ededup store, asset repositories, the shared engine, and the worker environment propagated by job management. No caller SHALL drop root-level connection settings because a nested `postgres` mapping is present.

#### Scenario: Root host with nested password in a caller
- **WHEN** `config` is `{host: company-db, postgres: {password: example-password}}` and any of those components connects
- **THEN** it uses host `company-db` and password `example-password`

#### Scenario: Schema resolved from either form
- **WHEN** `config` sets `schema` at its root and no `postgres.schema`
- **THEN** the incremental metadata store and the ededup store use the root `schema`

### Requirement: Legacy job management PostgreSQL section keeps precedence
`job_management.postgres` (the legacy format) SHALL keep replacing `job_management.storage.config.postgres` as a whole, as it does before this change. The mixed flat and nested rule then applies to the resulting `postgres` mapping and the root keys. When both sections are present, a warning that names the ignored `storage.config.postgres` section SHALL be logged, without logging any setting values.

#### Scenario: Old and new formats both present
- **WHEN** `job_management.postgres.host` is `old-db` and `job_management.storage.config.postgres.host` is `new-db`
- **THEN** the connection uses `old-db`, the nested `storage.config.postgres` section is ignored, and a warning is logged

#### Scenario: Only the new format
- **WHEN** only `job_management.storage.config.postgres.host` is set to `new-db`
- **THEN** the connection uses `new-db` and no warning is logged

### Requirement: Deterministic job stats directory layout
The filesystem job stats store SHALL place job statistics and node run directories under a `job_stats` directory. When an explicit `base_dir` is provided, the store SHALL append `job_stats` unless the path already ends with `job_stats`. This rule SHALL apply equally to `base_dir` from the config file and to `DOCPIPE_JOB_STATS_BASE_DIR`.

#### Scenario: Configured base directory without job_stats suffix
- **WHEN** `job_management.storage.config.base_dir` is `./data`
- **THEN** job statistics are written to `./data/job_stats/<job_run_id>/job_stats.json`

#### Scenario: Configured base directory already ending in job_stats
- **WHEN** `job_management.storage.config.base_dir` is `./data/job_stats`
- **THEN** job statistics are written to `./data/job_stats/<job_run_id>/job_stats.json` without duplicate nesting

#### Scenario: Environment override uses the same rule
- **WHEN** `DOCPIPE_JOB_STATS_BASE_DIR` is `/mnt/stats`
- **THEN** job statistics are written to `/mnt/stats/job_stats/<job_run_id>/job_stats.json`

#### Scenario: Existing runs under the old layout
- **WHEN** runs exist at `<base_dir>/<job_run_id>/`
- **THEN** those runs are not listed by the store until moved, and changing `base_dir` in configuration does not keep them readable without moving files; operators SHALL move existing run directories into `<base_dir>/job_stats/` as described in the proposal's Breaking Changes section
