# EntityStoreOperator

Stores the curated entities of each document in DuckDB or PostgreSQL tables and passes the data through unchanged.

- **Short Name:** `entity_store`
- **Category:** Storage

---

## Overview

`EntityStoreOperator` reads the curated entities that `EntityCurationOperator` writes to the
`transformed_entities` column. Each key of that JSON object names an entity table. A JSON object
becomes one row of its table, and a list of objects becomes one row per object.

Tables are created on first use and gain new columns when documents bring new fields. Rows are
upserted by `id`, so running the same flow again updates the rows instead of duplicating them.
The operator returns the input table unchanged.

---

## Key Features

- DuckDB (file or in-memory) and PostgreSQL backends behind `TableStoragePort`
- One table per entity type, with the configurable `table_prefix` (default `entity_`)
- PostgreSQL tables in their own schema (default `docpipe_entities`), created if needed
- Upsert by a row `id` built from the document id, so re-runs are idempotent
- Automatic schema evolution when documents bring new fields
- Per-document error handling: a document or table that cannot be stored fails only the affected documents
- No credentials in the flow: the PostgreSQL connection comes from `global_storage.config` in `docling-pipelines-config.yaml`

---

## Operator Configuration

```json
{
  "type": "entity_store",
  "name": "store_entities",
  "config": {
    "data_backend": "postgres",
    "schema": "docpipe_entities",
    "table_prefix": "entity_"
  },
  "depends_on": ["entity_curation"]
}
```

---

## Parameters

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `data_backend` | string | No | `duckdb` | Database that stores the entities: `duckdb` or `postgres` |
| `database_path` | string | No | `:memory:` | DuckDB database file, or `:memory:`. Used by the `duckdb` backend. A file must resolve to a location under the data root set by `DOCPIPE_DATA_PATH` (default `<project root>/data`). A relative path is resolved against the process working directory |
| `schema` | string | No | `docpipe_entities` | PostgreSQL schema of the entity tables. Used by the `postgres` backend |
| `table_prefix` | string | No | `entity_` | Prefix of every entity table name. Letters, digits and underscores only |
| `entities_column` | string | No | `transformed_entities` | Column that holds the curated entities of each document |

The `postgres` backend connects with the `global_storage.config` section of `docling-pipelines-config.yaml`:

| Key | Default | Description |
|---|---|---|
| `host` | `localhost` | Server host |
| `port` | `5432` | Server port |
| `database` | `docpipe` | Database name |
| `user` | `docpipe_user` | User name |
| `password` | — | Password (required) |
| `pool_size`, `max_overflow`, `pool_timeout` | `5`, `10`, `30` | Connection pool settings |

Connection settings in the operator configuration are rejected: the flow configuration is stored
with every run.

---

## Output Columns

This operator does not add or remove columns. The original input table is returned unchanged.

**Required input columns:**

| Column | Type | Description |
|---|---|---|
| `id` | string | Document identifier, used in the row ids of the entity tables |
| `transformed_entities` | string | Curated entities as a JSON object (configurable with `entities_column`) |

**Entity table columns:**

| Column | Description |
|---|---|
| `id` | Row id: `<document id>:<entity table>` for an object, `<document id>:<entity table>:<index>` for a list item |
| `entity_id` | The entity's own `id` field, if it has one. An entity that has its own `entity_id` field keeps that value |
| other columns | The fields of the entity |

---

## Examples

### Example 1 — DuckDB file

```json
{
  "type": "entity_store",
  "name": "store_entities",
  "config": {
    "data_backend": "duckdb",
    "database_path": "data/duckdb/entities.duckdb"
  },
  "depends_on": ["entity_curation"]
}
```

With curated entities `{"Invoice": {"id": "INV-1", "total": 120.5}, "Invoice_line_items": [{"sku": "A"}, {"sku": "B"}]}`
for document `doc1`, the operator writes:

- `entity_Invoice`: one row with `id` `doc1:Invoice`, `entity_id` `INV-1` and `total` `120.5`
- `entity_Invoice_line_items`: rows `doc1:Invoice_line_items:0` and `doc1:Invoice_line_items:1`

### Example 2 — PostgreSQL with a custom schema and prefix

```yaml
# docling-pipelines-config.yaml
global_storage:
  type: postgres
  config:
    host: db.internal
    database: docpipe
    user: docpipe_user
    password: ...
```

```json
{
  "type": "entity_store",
  "name": "store_invoice_entities",
  "config": {
    "data_backend": "postgres",
    "schema": "finance_entities",
    "table_prefix": "inv_"
  },
  "depends_on": ["entity_curation"]
}
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `PostgreSQL connection is not configured` | No `password` in `global_storage.config` | Set the connection keys under `global_storage.config` in the config file |
| `Failed to connect to PostgreSQL storage` when the flow starts | The server cannot be reached with the configured settings | Check host, port, database and user |
| `PostgreSQL connection settings are not accepted in the operator configuration` | The operator config has a `postgres` block | Remove it and use the environment variables |
| `Database path must be within <data root>` or `Path traversal patterns (..) are not allowed` | `database_path` resolves outside the data root, or contains `..` | Use a path under the data root, or set `DOCPIPE_DATA_PATH` to the directory that should hold the databases |
| Document failed with `Entity table name ... is reserved` | The prefixed table name starts with `docpipe_` or `pg_`, or is `document_sets` | Use another `table_prefix` |
| Document failed with `Invalid entity table name` | The curated JSON key has characters other than letters, digits and underscores, or the name is longer than 63 characters | Fix the target table names in the document class schema |
| Document failed with `Column ... has type ..., which cannot store values of type ...` | A field changed type after the table was created (an integer column taking float values is widened instead) | Keep field types stable, or store the field under a new name |
| Document skipped with `Column 'transformed_entities' is empty` | No entities were curated for the document | Check the upstream `EntityCurationOperator` |

---

## Architecture

### Column types

Each entity table gets one type per column. When documents in one batch give a field different
types, integers and floats become floats, and any other mix becomes text (JSON text for nested
values). A field that is null in every document of the batch is not added until a document has a
value for it. Nested values are stored as JSON (`JSONB` in PostgreSQL) and read back as JSON text.

The first batch that writes a column fixes its type. When a later batch writes float values into an
integer column, the column is widened to a double-precision float, so `5.5` is never rounded to `6`.
Other type changes, such as text into a number column, fail the documents of that table.

### Shared PostgreSQL backend

The `postgres` backend is `PostgresTableStorage`, the backend-generic `TableStoragePort`
implementation that the document set operator will also use for its content tables. The two
stay apart in one database by schema and table prefix:

| Component | Schema | Table prefix |
|---|---|---|
| `EntityStoreOperator` | `docpipe_entities` (`schema`) | `entity_` (`table_prefix`) |
| `DocumentSetOperator` content tables | not on PostgreSQL yet (DuckDB at `database_path`) | — |

### Pipeline placement

```mermaid
graph LR
    A[ingest_source] --> B[extract]
    B --> C[entity_curation]
    C --> D[entity_store]
```
