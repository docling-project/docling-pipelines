# Docling Pipelines Advanced Configuration Guide

This guide covers advanced configuration topics for production deployments, distributed execution, and performance optimization.

## Table of Contents

1. [Job Stats Storage Configuration](#job-stats-storage-configuration)
2. [Incremental Metadata Configuration](#incremental-metadata-configuration)
3. [Failed Document Resumption Configuration](#failed-document-resumption-configuration)
4. [Docling Converter Pool Configuration](#docling-converter-pool-configuration)
5. [Asset Metadata Storage Configuration](#asset-metadata-storage-configuration)
6. [Ededup Shared Storage Guidance](#ededup-shared-storage-guidance)
7. [Execution Models](#execution-models)
8. [Breaking Changes from the Central Config Loader](#breaking-changes-from-the-central-config-loader)
9. [Breaking Changes from Storage Normalization](#breaking-changes-from-storage-normalization)

---

## Job Stats Storage Configuration

Docling Pipelines supports pluggable job stats storage for job runs, node execution state, and micro-batch progress tracking.

### Available Backends

- **In-memory** - test and development scenarios
- **Filesystem storage** - local file-backed persistence
- **DuckDB** - embedded database for local development (no server required)
- **PostgreSQL** - durable storage for concurrent and distributed execution

### Backend Selection

Job-management components are wired through [`JobManagementFactory`](../../src/docpipe/core/job_management/adapters/config/job_management_factory.py). The backend is selected from the central config file (`docling-pipelines-config.yaml`, or the path in `DOCPIPE_CONFIG_PATH`), which is read by `DocpipeConfigLoader`.

```yaml
job_management:
  framework:
    type: default
    config: {}
  storage:
    type: filesystem
    config:
      base_dir: ./data
```

This allows users to configure:

- the job framework type via `job_management.framework.type`
- the job stats storage backend and its settings via `job_management.storage`
- the flow repository via `assets_management.flow_repository` (`FLOW_REPOSITORY_BASE_DIR` is not read)

Environment variables that still apply on the submitter:

- `DOCPIPE_CONFIG_PATH` (location of the config file)

PostgreSQL connection settings and the job stats `base_dir` are read **only** from the config file. The `DOCPIPE_POSTGRES_*`, `DOCPIPE_JOB_STATS_BASE_DIR`, `DOCPIPE_STORAGE_BACKEND` and `DOCPIPE_FRAMEWORK_TYPE` variables are not read, and `JobManagementFactory.resolve_worker_env()` no longer writes them into worker environments. Workers load the same config file through `DOCPIPE_CONFIG_PATH`. See [Breaking changes](#breaking-changes-from-the-central-config-loader).

Effective precedence for job-management runtime selection is:

1. `job_management.storage` in the config file
2. `global_storage` in the config file
3. built-in default (see [Default backend](#default-backend))

The config file is read once per process and cached. Changes to `DOCPIPE_CONFIG_PATH` or to the file made after the first read are ignored until the process restarts (or `DocpipeConfigLoader.reset()` is called, which is intended for tests).

#### Default backend

When the config file is absent, or neither `job_management.storage` nor `global_storage` sets a type, job stats use the **in-memory** backend. Nothing is written to disk, and run history is lost when the process exits. This differs from the other storage-backed services (incremental metadata, job run reports, flow definition snapshots), which default to **filesystem**.

To persist job stats, configure a backend explicitly:

```yaml
job_management:
  storage:
    type: filesystem
    config:
      base_dir: ./data
```

Alternatively, set `global_storage.type`; job management uses it when it has no `job_management.storage` block. A type configured in either place always takes precedence over the in-memory default.

### Filesystem Storage Guidance

Filesystem storage is useful for single-host execution and simple local testing.

Important requirements:

- the job stats base directory must be writable
- for distributed Prefect workers, the configured path must resolve to the same shared filesystem location for the submitter and workers
- local-only paths on the submitter machine are not sufficient for distributed workers
- workers read `base_dir` from the same config file (`DOCPIPE_CONFIG_PATH`); a relative `base_dir` resolves against each worker's working directory, so use an absolute path for distributed workers

### DuckDB Guidance

DuckDB is an embedded analytical database that provides persistent storage without requiring a server. It's ideal for local development and testing.

Use DuckDB when:

- you want persistent storage without running a database server
- you need SQL query capabilities for analyzing job statistics
- you're working in a single-host environment
- you want faster queries than JSON storage

Configuration example:

```yaml
job_management:
  storage:
    type: duckdb
    config:
      database_path: ./data/duckdb/job_stats.duckdb
```

DuckDB defaults to `<DOCPIPE_DATA_PATH>/duckdb`, or `<project-root>/data/duckdb` when unset, resolved at startup.
Job stats use `job_stats.duckdb`; document sets and libraries share the default `document_sets.duckdb` file.
Explicit `database_path` settings take precedence over `DOCPIPE_DATA_PATH`, including the YAML example above.

The shipped root [`docling-pipelines-config.yaml`](../../docling-pipelines-config.yaml) explicitly sets the document-set
`database_path` to `data/duckdb/document_sets.duckdb`. Setting `DOCPIPE_DATA_PATH` alone does not move the document-set
database used by the API. The environment-based default applies only when no `database_path` is configured.

**Compatibility limitation:** With the shipped YAML and `DOCPIPE_DATA_PATH` pointing to a different data root, a flow
with a `document_set` node that has no explicit `database_path` uses the environment-based default, while the API keeps
the YAML path. These consumers previously used the same file when launched from the project root. To share a database,
set the same absolute `database_path` in the API's document-set repository configuration and the operator's configuration.

Important notes:

- DuckDB stores all data in a single file
- Not recommended for distributed execution (use PostgreSQL instead)
- Provides SQL interface for querying job statistics
- See [`examples/duckdb_job_stats/`](../../examples/duckdb_job_stats/) for usage examples

### PostgreSQL Guidance

PostgreSQL is the recommended backend for multi-process and distributed execution because it provides durable shared storage and stronger concurrency behavior than file-backed JSON storage.

Use PostgreSQL when:

- multiple workers need to update job stats concurrently
- workers do not share a reliable filesystem path
- you need a single durable backend for job status APIs
- you want workers on different containers, pods, or machines to share a single backend without filesystem coupling

### Metadata Aggregation Maintenance

Node stats are aggregated on the read path, not in the storage adapter. When operators add new metadata fields, maintainers must review [`DEFAULT_STRATEGIES`](../../src/docpipe/core/job_management/application/aggregation/strategies.py) and update it if the field should not use the default `LAST` aggregation behavior.

See [`docs/internals/NODE_METADATA_AGGREGATION_STRATEGY.md`](../internals/NODE_METADATA_AGGREGATION_STRATEGY.md) for the maintainer workflow.

### Distributed Execution and Work Pool Environment Inheritance

For distributed Prefect execution, work pool runtime configuration is modeled in [`work_pool_config.py`](../../src/docpipe/core/orchestration/prefect/config/work_pool_config.py) and applied by [`WorkPoolAdapter`](../../src/docpipe/core/orchestration/prefect/adapters/work_pool_adapter.py).

Important behavior:

- worker `env` values configured directly in the work pool take highest precedence
- if job-management env values are omitted from the work pool config, workers inherit the submitter's effective job-management configuration
- the inherited effective configuration is resolved from:
  - submitter environment variables
  - code defaults

This makes it possible to configure job management via environment variables per environment or per deployment.

For full distributed execution examples and work-pool-specific configuration, see [`DISTRIBUTED_EXECUTION_GUIDE.md`](../integrations/prefect/DISTRIBUTED_EXECUTION_GUIDE.md).

---

## Asset Metadata Storage Configuration

Document sets and document libraries store their metadata (name, description, statistics, library membership) and the document set attachment references through a pluggable asset repository. The backend is selected per asset type under `assets_management` in `docling-pipelines-config.yaml`.

### Available Backends

| `type` | Repository | Use when |
|---|---|---|
| `duckdb` (default in the shipped config) | `DuckDBAssetRepository` | Single process, local development. DuckDB is an embedded single-writer file, so only one process can write to it at a time. |
| `postgres` | `PostgresAssetRepository` | More than one API replica or worker reads and writes the same document sets and libraries. |

The repositories are created by [`AssetRepositoryFactory`](../../src/docpipe/core/assets/common/factories/repository_factory.py). Both the REST API and the `document_set` operator resolve the backend from the same configuration, so flow runs and API requests always see the same records.

### PostgreSQL Configuration

```yaml
assets_management:
  documentset_repository:
    type: postgres
    config:
      database_path: data/duckdb/document_sets.duckdb  # document set data tables (DuckDB)
      host: localhost
      port: 5432
      database: docpipe_oss
      user: postgres
      password: password
      schema: docpipe_assets
      pool_size: 5
      max_overflow: 10
      pool_timeout: 30

  documentlibrary_repository:
    type: postgres
    config:
      host: localhost
      database: docpipe_oss
      user: postgres
      password: password
```

Configuration rules:

- Connection keys use the same names as the PostgreSQL job stats store (`host`, `port`, `database`, `user`, `password`, `pool_size`, `max_overflow`, `pool_timeout`). They are read from the config file only; environment variables are not used.
- A password is required. Without one, startup fails with a `RepositoryConfigurationException` that names the missing setting.
- The backend type is set with `type` in the config file; `DOCUMENTSET_REPOSITORY_TYPE` and `DOCUMENTLIBRARY_REPOSITORY_TYPE` are not read.
- `schema` is optional (default `docpipe_assets`) and must be a lowercase PostgreSQL identifier.

### Schema and Concurrency

- The tables `<schema>.asset_records` and `<schema>.asset_attachments` are created automatically on first use. Creation runs inside one transaction guarded by a PostgreSQL advisory lock, so several replicas can start at the same time.
- Each asset is stored as one JSONB row keyed by collection (`document_sets`, `document_libraries`, `document_set_attachments`) and asset ID.
- Asset names are unique per collection, enforced by a database constraint. When two replicas create the same document set at the same moment, one insert wins and the other receives a `409` conflict, which the document set service resolves by returning the existing set.
- Every write runs in its own transaction. Updates lock the target row (`SELECT ... FOR UPDATE`).
- The asset tables live in their own schema, separate from the job stats tables and their Alembic migrations.

### Scope

The `postgres` backend covers asset metadata and attachment references. The document set data tables (the stored PyArrow rows) are still written by the data store selected with the `document_set` operator option `data_backend` (DuckDB by default) at `database_path`. DuckDB lets only one process open a database file for writing, so in multi-replica deployments plan which process writes each data store file.

---

## Incremental Metadata Configuration

Docling Pipelines supports incremental processing to avoid reprocessing unchanged input data. Incremental metadata stores processing state such as file identity and modification information so ingest operators can determine whether an item is new, changed, or already processed.

### Deployment Modes and Backend Selection

The choice of incremental metadata backend depends on your deployment topology:

| Deployment Mode | Supported Backend | Description |
|---|---|---|
| **Distributed execution** (workers on multiple hosts / pods) | `postgres` only | Multi-replica safe using transaction-scoped PostgreSQL advisory locks (`pg_advisory_xact_lock`) and bounded lock timeouts. |
| **Single machine** (threads and processes on one host) | `postgres` or `filesystem` | Single-host POSIX concurrency using `portalocker` shared/exclusive file locks. |

> **Important:** The `filesystem` backend is strictly limited to a single host's local POSIX filesystem. It is **unsupported on NFS, FUSE, or network/object-store mounts** because POSIX file-locking semantics (`flock`/`fcntl`) are unreliable or non-functional across network file systems.

### Configuration

Use the `incremental_metadata` section in `docling-pipelines-config.yaml`:

```yaml
incremental_metadata:
  storage:
    type: "filesystem"  # Options: filesystem, postgres
    config:
      base_dir: "./data"
      lock_timeout: 30.0  # Optional, default: 30.0 seconds
```

This configuration is the single source of truth for incremental metadata backend selection and runtime settings.

### Storage Backends

#### Filesystem Backend

The `filesystem` backend stores metadata records as Parquet files partitioned by job ID (`<base_dir>/<job_id>/inc_update_metadata/inc_update_metadata.parquet`). Concurrency is managed via `portalocker` using a dedicated lock file (`.locks/metadata.lock`):

- **Shared read locks (`LOCK_SH`)**: Concurrent readers (`get_processed_docs`, `get_soft_deleted_doc_ids`) run simultaneously without blocking one another.
- **Exclusive write locks (`LOCK_EX`)**: Write operations (`upsert_records`, `mark_missing_docs_as_deleted`, `purge_soft_deleted_docs`, `delete_docs`, `clear`) acquire an exclusive lock, ensuring atomic updates and safe temporary file replacement.
- **Reads of unknown jobs**: Reading a job that has no data yet returns an empty result without creating directories or lock files. Writes create `.locks/` on demand.
- **Lock file retention**: The `.locks/metadata.lock` file is permanent and is retained even when `clear()` removes data files, preserving POSIX file-locking coordination across processes.

```yaml
incremental_metadata:
  storage:
    type: "filesystem"
    config:
      base_dir: "./data/incremental_metadata"
      lock_timeout: 30.0  # Optional float in seconds, default: 30.0
```

#### PostgreSQL Backend

The `postgres` backend stores incremental records in a relational table with compound primary key `(job_id, id)`. It provides robust, multi-replica-safe concurrency for distributed workers:

- **Per-job write serialisation**: Write transactions set `lock_timeout` and acquire `pg_advisory_xact_lock(hashtext('<schema>.inc_update_metadata:<job_id>'))` to prevent race conditions during compound operations like diffing or batch updates.
- **Lock wait bounds**: The `lock_timeout` setting (in seconds, default `30.0`) bounds advisory lock and row lock acquisition. Timeouts roll back the transaction cleanly and raise `LockTimeoutError`.
- **Set-based SQL**: Batch upserts use chunked `INSERT ... ON CONFLICT (job_id, id) DO UPDATE`, and missing document deletion uses set-based `UPDATE ... WHERE id <> ALL(:ids) RETURNING id`.
- **Lock-free reads**: Read methods execute MVCC queries without acquiring advisory locks.

```yaml
incremental_metadata:
  storage:
    type: "postgres"
    config:
      lock_timeout: 30.0  # Optional float in seconds, default: 30.0
      host: "${POSTGRES_HOST:-localhost}"
      port: 5432
      database: "${POSTGRES_DB:-docpipe}"
      user: "${POSTGRES_USER:-docpipe_user}"
      password: "${POSTGRES_PASSWORD}"
      schema: "incremental_metadata"
```

### Lock Timeout and Error Handling

Both backends use a unified timeout model:

- `lock_timeout` is configured as a finite positive number of seconds (default `30.0`). Zero, negative, non-numeric, boolean, `inf` and `nan` values are rejected at startup. For PostgreSQL, the value is rounded up to a whole millisecond (minimum 1 ms), because PostgreSQL treats `lock_timeout = 0` as "wait indefinitely".
- If a lock cannot be acquired within `lock_timeout`, the store raises `LockTimeoutError` (a subclass of `FlowExecutionFailedException`).
- All write methods (`upsert_records`, `mark_missing_docs_as_deleted`, `unmark_soft_deleted_docs`, `purge_soft_deleted_docs`, `delete_docs`, `clear`) automatically retry on `LockTimeoutError` with exponential backoff: 5 attempts in total, sleeping 1s, 2s, 4s and 8s between them, before the final `LockTimeoutError` is raised. The worst-case wait is therefore roughly 5 x `lock_timeout` plus 15s. Read methods do not retry.
- At the service layer (`IncrementalUpdateService`), any unhandled store error is surfaced as `FlowExecutionFailedException` with `LockTimeoutError` preserved as `__cause__`.

> **Upgrade note:** The default `lock_timeout` for the `filesystem` backend was reduced from `120.0` to `30.0` seconds. Filesystem write operations hold an exclusive lock while they read, merge and rewrite the Parquet file, so on large datasets a write that previously took between 30 and 120 seconds can now fail with `LockTimeoutError`. If you have such workloads, set `lock_timeout` explicitly, for example `lock_timeout: 120.0`.

> **Note on backend names:** Only `filesystem` and `postgres` are valid `type` values. Earlier revisions of this guide listed `json` and `parquet` backends; those names were never registered and are rejected with an "Unknown incremental metadata store backend" error. Use `filesystem` for local Parquet storage.

### Operational Guidance: Empty Source Listings

When `mark_missing_docs_as_deleted` is called with an empty list of current document IDs, all existing non-deleted records for that job are marked as soft-deleted.

If a data source returns an empty listing unexpectedly (for example, due to a transient network glitch, an unmounted directory, or an overly restrictive filter), running missing-doc detection would unintentionally soft-delete all previously indexed documents. Pipeline authors and orchestrators should validate source listings before invoking incremental diffing to guard against unintentional bulk deletion.

### Environment Variables for Sensitive Data

Use environment variable substitution in `docling-pipelines-config.yaml` for credentials and deployment-specific values:

```yaml
incremental_metadata:
  storage:
    type: "postgres"
    config:
      lock_timeout: 30.0
      host: "${INCR_META_DB_HOST:-localhost}"
      port: "${INCR_META_DB_PORT:-5432}"
      database: "${INCR_META_DB_NAME:-docpipe}"
      user: "${INCR_META_DB_USER:-docpipe_user}"
      password: "${INCR_META_DB_PASSWORD}"
      schema: "${INCR_META_DB_SCHEMA:-incremental_metadata}"
```

Guidance:

- use `${VAR_NAME}` for required secrets
- use `${VAR_NAME:-default}` for optional values with safe defaults
- do not commit real credentials into version control

See [`docling-pipelines-config.yaml.example`](../../docling-pipelines-config.yaml.example) for complete backend examples and environment variable patterns.

---

## Failed Document Resumption Configuration

When [`enable_failed_doc_resumption`](../reference/GLOBAL_CONFIG.md#enable_failed_doc_resumption) is `true`, failed documents are resumed at the node where they failed. Two repositories back this feature, and both are configured under the `resumption` section of `docling-pipelines-config.yaml`:

```yaml
resumption:
  record_repository:
    type: filesystem     # "filesystem" or "duckdb"
    config:
      base_dir: ./data   # Optional, defaults to DOCPIPE_DATA_PATH (or ./data) for filesystem
  table_repository:
    type: filesystem
    config: {}           # base_dir is not allowed here
```

Or using DuckDB for the failure records repository:

```yaml
resumption:
  record_repository:
    type: duckdb
    config:
      database_path: ./data/duckdb/resumption.duckdb  # Optional, defaults to <DOCPIPE_DATA_PATH>/duckdb/resumption.duckdb
  table_repository:
    type: filesystem
    config: {}
```

> **Note:** `table_repository.type` must match how node outputs are written. The executors always save node outputs as parquet files on disk (through `DataAccess`), so `filesystem` is the only type that can read them. Another type would read from storage that nothing writes to and find no documents to resume.

| Repository | Purpose | Backends & Configuration |
|---|---|---|
| `record_repository` | Stores the failure records (failed node, `job_run_id`, micro-batch number, error message) | `filesystem` (`base_dir`, defaults to `DOCPIPE_DATA_PATH` / `./data`) or `duckdb` (`database_path`, defaults to `<DOCPIPE_DATA_PATH>/duckdb/resumption.duckdb`). |
| `table_repository` | Reads the intermediate node output saved by the failed run | `filesystem`. `base_dir` is not supported; the repository is rooted at the output folder that `DataAccessUtils` defines for node outputs (`DOCPIPE_DATA_PATH` by default, or `data_local_config.output_folder`). Setting `base_dir` makes creation of the resumption service fail. |

Both repositories default to `filesystem` when the section is omitted. An unknown `type` fails with an error that lists the available types. Backends register themselves with the `@register_resumption_record_repository` and `@register_resumption_table_repository` decorators and a `STORE_BACKEND` class attribute.

> **Note:** DuckDB allows only one writer at a time, since parallel micro-batches write records at the same time. Access to the DuckDB database file is serialized automatically across workers.

> **Note:** As with the incremental metadata `filesystem` backend, every worker that resumes a job must see the same `DOCPIPE_DATA_PATH`, because resumption reads node output written by a previous run.

---

## Ededup Shared Storage Guidance

`EdedupOperator` records admitted hashes persistently by job, flow node, and run. Configure its registry under
`ededup.storage` in `docling-pipelines-config.yaml`; this is separate from `incremental_metadata.storage` and the
flow's `global_config`.

For workers on separate hosts or pods, use a shared PostgreSQL database and schema. Configure the same connection
settings and schema for every worker, and grant the database role permission to create the schema and `hashes` table
or provision those objects ahead of time. The default schema is `ededup_registry`.

```yaml
ededup:
  storage:
    type: postgres
    config:
      schema: ededup_registry
```

Connection settings come from the config file only (`host`, `port`, `database`, `user`, `password`, set in the
storage `config` block or in `global_storage.config`). If using filesystem storage instead,
every worker must see the same shared filesystem path and support reliable file locking and atomic replacement. A
pod-local directory does not coordinate admissions between pods; use PostgreSQL when workers cannot share a reliable
filesystem. See [Global Configuration](../reference/GLOBAL_CONFIG.md#ededup-registry-storage) and the
[operator reference](../reference/OPERATORS.md#ededupoperator) for precedence and path details.

---

## Docling Converter Pool Configuration

The `extract_operator` reuses Docling converters through a pool that is shared by every flow and job in the process, so its limits are process-wide settings in `docling-pipelines-config.yaml` rather than flow or operator parameters:

```yaml
docling:
  converter_pool:
    size: 8                 # default: min(2 x CPU count, 16)
    idle_ttl_seconds: 600   # 0 = keep idle converters until the process exits
```

The environment variables `DOCPIPE_DOCLING_CONVERTER_POOL_SIZE` and `DOCPIPE_DOCLING_CONVERTER_IDLE_TTL_SECONDS` take precedence over the file. See [Converter Reuse and Pool Sizing](../operators/extract/extract_operator_readme.md#converter-reuse-and-pool-sizing) for sizing guidance.

---

## Execution Models

Docling Pipelines uses Prefect as its orchestration engine and supports two Prefect execution modes:

### Ephemeral Mode (Default)

By default, Docling Pipelines runs Prefect in **ephemeral mode** with a temporary in-memory server. This mode is ideal for:

- Development and testing
- Small to medium workloads (< 1000 documents)
- Single-machine processing
- Quick prototyping and learning

**How it works:**

- Prefect server runs temporarily in-memory
- No external Prefect server setup required
- Automatic cleanup after execution
- Zero configuration needed

**Usage:**

```bash
# Simply run your flow - Prefect ephemeral mode is automatic
docling-pipelines --flow-file sample_flows/quickstart/complete_pipeline_ollama.json
```

### Distributed Execution with Prefect Work Pools (Optional)

For production workloads and large-scale processing, Docling Pipelines supports **Prefect's distributed execution** using work pools and workers.

**When to use:**

- Processing large document collections (1000+ documents)
- Horizontal scaling across multiple machines
- Production deployments with high availability
- Resource-intensive operations requiring distributed processing

**Deployment options:**

1. **Local POC**: Test distributed patterns with Prefect server and workers on a single machine
2. **Docker Compose**: Multi-worker setup with containerized Prefect infrastructure

For complete setup instructions, work pool configuration, and deployment guides, see:

**[Prefect Distributed Execution Guide](../integrations/prefect/DISTRIBUTED_EXECUTION_GUIDE.md)**

This guide covers:

- Prefect server and work pool setup
- Worker deployment for different environments
- Batch storage strategies (inline and local filesystem)
- Docker deployment configurations
- Troubleshooting and performance tuning

---

## Breaking Changes from the Central Config Loader

Reading `docling-pipelines-config.yaml` is now centralised in `DocpipeConfigLoader` ([`config_utils.py`](../../src/docpipe/utils/infrastructure/config_utils.py)), and every storage factory resolves its backend through it. The change is intentional and alters the behavior below. Review it before upgrading an existing deployment.

### Configuration behavior

| Area | Before | Now | Migration |
|---|---|---|---|
| `DOCPIPE_STORAGE_BACKEND`, `DOCPIPE_FRAMEWORK_TYPE` | Overrode `job_management` in the YAML on the submitter | Not read and no longer written to workers | Set `job_management.storage.type` and `job_management.framework.type` in the config file |
| `global_storage.config` and `global_storage.postgres` | Merged into job management, incremental metadata, job run reports and flow definition snapshots | Used only when the service has **no** `storage` block, and never merged with a service block | Copy the needed `config` and `postgres` values into each service's `storage` block |
| Legacy job-management keys `storage_backend`, `storage_config` | Selected the backend and merged config | Ignored | Use `job_management.storage.type` and `job_management.storage.config` |
| `store:` key under `job_management` | Documented form | `storage:` is the documented form. `store:` is still accepted when `storage:` is absent | Rename `store:` to `storage:` |
| `DOCPIPE_INCREMENTAL_BASE_DIR` | Set the filesystem incremental store directory | Removed | Set `incremental_metadata.storage.config.base_dir` |
| Config file lifetime | Re-read by each factory call | Read once per process and cached | Restart the process, or call `DocpipeConfigLoader.reset()` in tests |

The default job-stats backend with no configuration is unchanged: **in-memory**.

A service `storage` block that sets only `config` and no `type` takes its type from `global_storage.type`, and otherwise from the built-in default.

#### Global storage is no longer merged

Before, `global_storage.config` was merged into the settings of job management, incremental metadata, job run reports and flow definition snapshots. Now the storage **type** is resolved from the service block, then `global_storage`, but the `config` values are never copied across.

```yaml
global_storage:
  type: postgres
  config:
    host: db.internal      # Before: reached job management and incremental metadata
    database: docpipe      # Now: ignored when a service has its own storage block, see below
```

Put the connection settings where each service reads them:

```yaml
job_management:
  storage:
    type: postgres
    config:
      host: db.internal
      database: docpipe

incremental_metadata:
  storage:
    type: postgres
    config:
      host: db.internal
      database: docpipe
```

Connection settings are read from the config file only. To avoid repeating them for every service, define them once under `global_storage` (`type: postgres`, `config: {host, port, database, user, password, ...}`) and leave the per-service `storage` blocks out.

### Python API changes

| Removed or renamed                                                                                                                                                                            | Replacement |
|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---|
| `from_config_file()`, `from_default_sources()`, `from_environment()` on `JobManagementFactory`, `IncrementalMetadataFactory`, `ContentStorageFactory`, `FlowDefinitionSnapshotStorageFactory` | `create_default_factory()` |
| Constructor keyword `backend=`                                                                                                                                                                | `storage_type=` |
| `list_backends()` on the job run report and flow definition snapshot factories                                                                                                                | `list_storage_types()` |
| `AssetRepositoryFactory` (`common/factories/asset_repository_factory.py`)                                                                                                                     | `AssetRepositoryFactory` (`common/factories/asset_repository_factory.py`) |
| Module constants `DEFAULT_CONFIG_PATH`, `ENV_CONFIG_PATH_KEY`, `ENV_INCREMENTAL_BASE_DIR_KEY` in the factory modules                                                                          | `docpipe.utils.infrastructure.config_utils` (`ENV_INCREMENTAL_BASE_DIR_KEY` is removed) |

---

## Breaking Changes from Storage Normalization

`postgres` is now the canonical PostgreSQL backend name. `postgresql` is no longer accepted as an alias. PostgreSQL connection settings must be flat (directly under `config`). These two changes are breaking. The two changes below are also breaking.

### PostgreSQL settings come from the config file only

`DOCPIPE_POSTGRES_HOST`, `DOCPIPE_POSTGRES_PORT`, `DOCPIPE_POSTGRES_DB`, `DOCPIPE_POSTGRES_USER`, `DOCPIPE_POSTGRES_PASSWORD`, `DOCPIPE_POSTGRES_SCHEMA`, `DOCPIPE_INCREMENTAL_POSTGRES_SCHEMA`, `DOCUMENTSET_REPOSITORY_TYPE` and `DOCUMENTLIBRARY_REPOSITORY_TYPE` are no longer read, and they are no longer forwarded to workers. Move their values into the `config` block of the matching storage section (`job_management`, `incremental_metadata`, `global_storage`, asset repositories). Workers read the same file through `DOCPIPE_CONFIG_PATH`. Empty values count as not set.

The same applies to the asset repositories' type and directory: `FLOW_REPOSITORY_TYPE`, `FLOW_REPOSITORY_BASE_DIR` and the matching `DOCUMENTSET_*` / `DOCUMENTLIBRARY_*` variables are no longer read. Set `assets_management.<asset>_repository.type` and `.config.base_dir` in the config file. A deployment that set only `FLOW_REPOSITORY_BASE_DIR` (for example the plain Docker Compose files) now stores flows in the `base_dir` of its config file, or in its collection directory under `~/Documents/pipeline/assets` (for example `~/Documents/pipeline/assets/flows`) when none is set, so existing flows appear to be missing until you set `base_dir` to the old directory. `PROJECT_REPOSITORY_BASE_DIR` is no longer read either; set `projects_management.project_repository.config.base_dir`.

Local repositories take a data-level `base_dir` (for example `./data`) and add their own sub-directory: flows go to `<base_dir>/flows` and projects to `<base_dir>/projects`. The sub-directory is not added when `base_dir` already ends with it, so configs that point directly at `.../flows` or `.../projects` keep working. The shipped `docling-pipelines-config.yaml` no longer points the flow and project repositories at `sample_flows` and `sample_projects`; set `base_dir` to those directories to keep using them.

Job stats tables are always created in the `docpipe_oss` schema.

### Job stats directory layout

`JsonJobStatsStore` now appends `job_stats` to an explicit `base_dir` unless the path already ends in `job_stats`. Run directories are always `<base_dir>/job_stats/<job_run_id>/`. Existing run directories located directly at `<base_dir>/<job_run_id>/` (for example under `./data/job_stats_store_data/` in previous versions) are no longer listed or read by the store. Setting `base_dir: <base_dir>/job_stats` does not keep existing runs readable without moving files.

The shipped `docling-pipelines-config.yaml` now sets `base_dir: ./data`, and runs are written under a `job_stats` directory, so new installs need no move. The all-in-one Docker config stores job stats in PostgreSQL, so this layout and the migration below do not apply to it. Existing installs that kept runs directly under their old `base_dir` (for example `./data/job_stats_store_data/`) still need the migration below.

The migration below is required for every configured `base_dir`. `DOCPIPE_JOB_STATS_BASE_DIR` is no longer read; set `base_dir` in the config file.

Move existing run directories into the `<base_dir>/job_stats/` subdirectory:

```bash
mkdir -p <base_dir>/job_stats
for d in <base_dir>/*/; do
  [ -f "${d}job_stats.json" ] && mv "$d" <base_dir>/job_stats/
done
```

Only directories that contain a `job_stats.json` file are run directories, so unrelated directories under `<base_dir>` (for example when `base_dir` is `./data`) are left in place. Here `<base_dir>` is the configured value without the `job_stats` suffix. The store logs a warning at startup when it finds run directories in the old location.

---

## Related Documentation

- **[User Guide: Pipeline Setup](../../USER_GUIDE_PIPELINE_SETUP.md)** - Basic setup and first pipeline
- **[Prefect Distributed Execution Guide](../integrations/prefect/DISTRIBUTED_EXECUTION_GUIDE.md)** - Detailed distributed execution setup
- **[Job Stats Management](../internals/NODE_METADATA_AGGREGATION_STRATEGY.md)** - Maintainer guide for metadata aggregation
