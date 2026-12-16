# Design

## Context

See proposal.md for motivation. This change does not touch config file loading or `global_storage` precedence; those are specified by `central-config-loader`. The two changes do not share a capability name, so archiving either one does not overwrite the other.

Starting behavior:
1. `JobManagementFactory` and `IncrementalMetadataFactory` recognized `"postgresql"`. `AssetRepositoryFactory` recognized `"postgres"`. `ededup_storage/factory.py` accepted only `{"filesystem", "postgresql"}`. `EntityStoreOperator` accepted only `"postgres"`.
2. Connection helpers read settings only from `config["postgres"]`, with `DOCPIPE_POSTGRES_*` fallbacks in some callers and a separate `job_management.postgres` section.
3. `JsonJobStatsStore` used an explicit `base_dir` verbatim. Its default path, from `get_data_path(sub_dir="/job_stats")`, already includes `job_stats`.

## Goals / Non-Goals

**Goals:**
- One canonical backend name, `"postgres"`, for every shared storage factory.
- One shape and one source for PostgreSQL connection settings: flat keys in the storage `config` of the config file.
- The same job stats directory layout whether `base_dir` is explicit or defaulted.

**Non-Goals:**
- Changing the config file reader or `global_storage` fallback (owned by `central-config-loader`).
- Changing SQL table definitions or migration contents.

## Decisions

### Decision 1: Canonical `"postgres"`, no alias
- **Choice**: `"postgres"` is canonical and matched case-insensitively. Every factory and operator that handles PostgreSQL (`JobManagementFactory`, `IncrementalMetadataFactory`, `AssetRepositoryFactory`, `StorageFactory.create_table_storage`, the ededup factory and `EntityStoreOperator`) rejects `"postgresql"`. The ededup factory still uses a custom provider registered under the exact name `"postgresql"`.
- **Rationale**: A single spelling removes the class of "wrong name for this service" failures. An earlier draft accepted the alias everywhere, and then in the ededup factory and entity store; review removed it so no service keeps two spellings.
- **Alternatives considered**: Renaming registered keys to `"postgresql"` (rejected: breaks existing `"postgres"` configs in asset and table storage). Accepting the alias everywhere (rejected after review: keeps two spellings alive).

### Decision 2: Flat settings from the config file only
- **Choice**: `connection.py` reads connection keys from the root of the storage `config` through one internal `_get(config, *keys, default=...)` helper, treating a missing, `null` or empty-string value as not set. `database` also accepts `db`. Built-in defaults: host `localhost`, port `5432`, database `docpipe`, user `docpipe_user`, pool 5/10/30. No password default: without one, `get_postgres_connection_string` returns `None`. No environment variable is read.
- **Rationale**: One source of truth, and the flow-run configuration cannot silently differ from the worker's. Keeping the logic in one module prevents the three connection functions from drifting.
- **Alternatives considered**: Nested-over-root precedence with `DOCPIPE_POSTGRES_*` overrides and a public `get_postgres_settings` helper (implemented first, then removed in review: three sources per key made the effective connection hard to predict, and the env override conflicted with `central-config-loader`'s config-file-only rule).

### Decision 2a: Callers pass the whole storage config
- **Choice**: The incremental metadata store, ededup store, asset repositories (`PostgresStorageUtils.get_engine`), `get_shared_postgres_engine` and `PostgresTableStorage` receive the storage `config` itself. `PostgresStorageUtils.get_postgres_section` is removed.
- **Rationale**: No caller extracts a sub-section, so no root key can be dropped on the way.

### Decision 2b: `job_management.postgres` removed
- **Choice**: `JobManagementFactory.create_default_factory` builds its configuration from `job_management.storage.config`, `framework_config` and `framework.config`. The legacy `job_management.postgres` section is ignored.
- **Rationale**: Keeping a sibling section with silent precedence over the storage block left deployments on the old database after the storage block changed. A single block removes that case.

### Decision 2c: Entity store settings from `global_storage.config`
- **Choice**: `EntityStoreOperator` lower-cases `data_backend` before validating it, reads connection settings from `global_storage.config`, and raises when the operator configuration contains PostgreSQL settings.
- **Rationale**: Flow configuration is stored with every run and must not hold credentials.

### Decision 2d: Fixed job stats schema and worker environment
- **Choice**: The job stats schema is the constant `docpipe_oss` in `models.py`, the migrations and Alembic `env.py`. `resolve_worker_env()` forwards only `DOCPIPE_ENABLE_CUSTOM_OPERATORS`. Alembic `env.py` uses the URL already on the Alembic config, otherwise builds it from `DocpipeConfigLoader.get_storage(key="job_management")`.
- **Rationale**: Workers read the same config file, so forwarding settings through the environment is redundant and a second source of truth.

### Decision 3: `job_stats` suffix on explicit `base_dir`
- **Choice**: In `JsonJobStatsStore.__init__`, when `base_dir` is given, set `resolved = Path(base_dir)` and append `job_stats` unless `resolved.name == "job_stats"`. The default branch is unchanged. When the directory is not already `job_stats`, `_warn_if_legacy_runs_exist` logs a warning for run directories that still sit directly under the old location. `JobManagementFactory` resolves a relative `base_dir` to an absolute path, applies the same rule, and creates the directory.
- **Rationale**: One rule for every entry point, matching the default layout. `DOCPIPE_JOB_STATS_BASE_DIR` no longer exists, so there is no second entry point.

### Decision 4: Directory resolution in the factories
- **Choice**: The incremental metadata, report content storage, project repository and DuckDB job stats factories resolve relative paths to absolute and create the directory (or the parent of `database_path`) before building the store.
- **Rationale**: Workers can start in a different working directory than the submitter; an absolute path removes the ambiguity and a missing directory no longer fails the first write.

## Risks / Trade-offs

- **[Risk] Existing runs disappear from listings after upgrade** (BREAKING):
  - *Mitigation*: Migration commands in proposal.md and `docs/guides/ADVANCED_CONFIGURATION.md`, plus the startup warning.
- **[Risk] Deployments that relied on `DOCPIPE_POSTGRES_*`, a nested `postgres` key, `job_management.postgres` or `"postgresql"` stop connecting or fall back to defaults** (BREAKING):
  - *Mitigation*: The Breaking Changes section in `docs/guides/ADVANCED_CONFIGURATION.md` lists every removed variable and key and where to move the value. A missing password produces an error that names the config key.
- **[Risk] A worker that cannot read the config file uses defaults**:
  - *Mitigation*: The Prefect adapter forwards `DOCPIPE_CONFIG_PATH`; documented in the distributed execution guide.
