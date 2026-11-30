# Design

## Context

See proposal.md for motivation. This change does not touch config file loading or `global_storage` precedence; those are specified by `central-config-loader`. The two changes do not share a capability name, so archiving either one does not overwrite the other.

Current behavior:
1. `JobManagementFactory` and `IncrementalMetadataFactory` recognize `"postgresql"`. `AssetRepositoryFactory` recognizes `"postgres"`. `ededup_storage/factory.py` accepts only `{"filesystem", "postgresql"}`. `EntityStoreOperator` accepts only `"postgres"`.
2. `get_postgres_connection_string` and `create_postgres_engine` read connection settings only from `config["postgres"]`.
3. `JsonJobStatsStore` uses an explicit `base_dir` verbatim. Its default path, from `get_data_path(sub_dir="/job_stats")`, already includes `job_stats`.

## Goals / Non-Goals

**Goals:**
- Accept `"postgres"` and `"postgresql"` in every storage factory and operator that handles PostgreSQL.
- Accept PostgreSQL connection settings either flat or nested, with one defined precedence rule.
- Make the job stats directory layout the same whether `base_dir` is explicit or defaulted.

**Non-Goals:**
- Changing the config file reader or `global_storage` fallback (owned by `central-config-loader`).
- Changing SQL table definitions or migrations.

## Decisions

### Decision 1: Canonical `"postgres"` with `"postgresql"` alias
- **Choice**: `"postgres"` is canonical. Each factory maps `"postgresql"` to its own registered key before lookup. The mapping lives in each factory's entry point, not in a shared helper, because the factories register different key sets.
- **Rationale**: Users with either spelling in existing configs keep working. No config migration is required for backend names.
- **Alternatives considered**: Renaming the registered keys to `"postgresql"` everywhere (rejected: breaks existing `"postgres"` configs in asset and table storage).

### Decision 2: Flat and nested PostgreSQL settings in `connection.py`
- **Choice**: Add one public helper in `connection.py`, `get_postgres_settings(config=...)`, used by the connection functions and by the callers that need `schema` or the resolved values. It builds the effective settings as follows, treating a missing, `null` or empty-string value as not set for every key:
  1. The environment variable for the key (`DOCPIPE_POSTGRES_*`), when set to a non-empty value.
  2. If `config["postgres"]` is a mapping, its keys.
  3. Any connection key that the nested mapping does not define is taken from the root of `config`.
  4. Any key defined in none of these falls back to the existing default.
- **Rationale**: Nested config keeps working unchanged. A partially nested config, such as `password` nested and `host` at the root, behaves predictably. Keeping the logic in one helper prevents the three functions from drifting.
- **Mixed-config scenario**: `config: {host: db-a, postgres: {password: secret}}` gives host `db-a` and the nested password. `config: {host: db-a, postgres: {host: db-b}}` gives host `db-b`, because nested wins over root for the key it defines. With `DOCPIPE_POSTGRES_HOST=env-db` set, both give host `env-db`.
- **Alternatives considered**: Raising an error for mixed configs (rejected: adds a failure mode the current code does not have). Normalizing in each factory (rejected: drift).

### Decision 2a: Callers pass the whole storage config
- **Choice**: Callers that today extract `config["postgres"]` before calling the connection helpers (incremental metadata store, ededup store, asset repository engine access, `get_shared_postgres_engine`, and the worker env loop in `JobManagementFactory`) pass the whole storage `config` instead. `get_shared_postgres_engine` builds its settings with `get_postgres_settings`, so a bare section still works as flat settings.
- **Rationale**: Updating only `get_postgres_settings` would leave `{host: company-db, postgres: {password: ...}}` broken in every caller that drops the root `host` first.

### Decision 2b: Legacy `job_management.postgres` keeps precedence
- **Choice**: `JobManagementFactory.create_default_factory` keeps replacing `storage.config.postgres` with `job_management.postgres` when both exist, as it does today. A warning names the ignored section and logs no values.
- **Rationale**: This preserves the behavior of the existing configuration format. The warning makes the silent override visible, so adding new settings cannot quietly leave a deployment on the old database.

### Decision 2c: Alias handling reaches the table storage factory
- **Choice**: `EntityStoreOperator` normalizes `"postgresql"` to `"postgres"` before validating `data_backend`, and `StorageFactory.create_table_storage` maps the alias before its type check.
- **Rationale**: The operator passes `data_backend` to the factory unchanged, so accepting the alias in only one of the two steps would still reject it.

### Decision 3: `job_stats` suffix on explicit `base_dir`
- **Choice**: In `JsonJobStatsStore.__init__`, when `base_dir` is given, set `resolved = Path(base_dir)` and append `job_stats` unless `resolved.name == "job_stats"`. The default branch is unchanged.
- **`DOCPIPE_JOB_STATS_BASE_DIR`**: This env var reaches the store through `_resolve_filesystem_base_dir` and the same constructor, so it gets the same suffix rule. It is not a special case. This is a breaking change for any deployment that sets the variable to a path not ending in `job_stats`; the proposal's migration note covers it.
- **Rationale**: One rule for every entry point, matching the default layout.
- **Alternatives considered**: Applying the suffix only in the config-file path (rejected: the env var would then produce a different layout from the config file for the same directory).

## Risks / Trade-offs

- **[Risk] Existing runs disappear from listings after upgrade** (BREAKING):
  - *Mitigation*: Migration commands in proposal.md. Note that changing `base_dir` in configuration (such as setting `base_dir: <base_dir>/job_stats`) does not keep existing runs readable without moving files; existing run directories located directly under `<base_dir>/<job_run_id>/` must be moved into `<base_dir>/job_stats/`.
- **[Risk] Existing test fixtures expect `<base_dir>/<job_run_id>` directly**:
  - *Mitigation*: Update fixtures to expect the `job_stats` segment, or pass a path already ending in `job_stats`.
- **[Risk] Mixed flat/nested configs are hard to read**:
  - *Mitigation*: Documented precedence in `docs/reference/GLOBAL_CONFIG.md`.
