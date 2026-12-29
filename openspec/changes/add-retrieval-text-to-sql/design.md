# Design

## Context

Phase 3 answers questions from vector stores. Phase 4 adds the other half of a document set: its DuckDB table. The data
store writes every document set as one table of a shared DuckDB file (`DuckDBDocumentSetStorage`). The attachment of a
set records `backend_type`, `database_path`, and `table_name`. By default the same file also holds the document set and
library metadata, the data cards, and unrelated sets, and all access to it goes through `DuckDBConnectionManager`, which
serializes every connection to a path with one lock.

Model-generated SQL is untrusted input to a database that holds other people's data. The design therefore uses two
independent gates (a validator, then a locked-down connection) and keeps everything else small.

## Goals / Non-Goals

Goals: one safe, bounded, read-only query per set, with failures contained and no infrastructure detail disclosed.
Non-goals: see the proposal.

## DDD layers

```text
core/retrieval/
  domain/
    models/sql.py                    SqlTableTarget, SqlOutcome, SqlErrorCategory
    ports/sql_engine_port.py         SQLEnginePort: describe(), execute(); CancelHandle
    ports/sql_target_source_port.py  SqlTargetSourcePort: target_for(document_set_id), none without a table of its own
  application/
    sql_validator.py                 SqlValidator (pure, staticmethods, module-constant allowlists)
    sql_retriever.py                 prompt -> validate -> execute -> bounded repair loop
  adapters/sql/
    duckdb_sql_engine.py             manager access, hardening, deadline, cancel, row cap
    engine_errors.py                 exception -> SqlErrorCategory (category only, no message kept)
    attachment_target_source.py      SqlTargetSourcePort over DocumentSetService.get_attachment_ref
utils/duckdb/connection_manager.py   optional lock_timeout_seconds
```

Rules respected: the application layer imports only ports; the factory wires the DuckDB engine and the attachment
adapter; pure helpers are `@staticmethod`; multi-parameter functions are keyword-only; `get_logger()` with `%s`.
Operators never touch DuckDB (rule 13 concerns operators). Retrieval is not an operator, and it still goes through the
storage manager and never calls `duckdb.connect` directly.

## Decisions

### D1. SQL is opt-in

`retrieval.sql.enabled` defaults to false, and SQL also needs `retrieval.llm`. Phase 3 can be enabled without taking
on this risk. When SQL is disabled or no LLM exists, a set with a table is searched through its vector stores only and
the response carries the note `sql_disabled`.

### D2. Eligibility and the file path

A set gets a SQL target only when all of these hold, and otherwise a generic note is recorded (`sql_unsupported_backend`,
`sql_target_invalid`):

- the attachment `backend_type` is `duckdb`;
- the attachment `database_path` equals the DuckDB path that the document set data store is configured with, compared
  after resolving it. The engine never opens a path taken from stored data alone, so a corrupted or forged attachment
  cannot make retrieval open another file (document sets written via a node-level `database_path` override are skipped
  with `sql_target_invalid` by design);
- `table_name` matches the identifier pattern the storage layer already enforces, and exists.

`DuckDBConnectionManager._get_file_lock` normalizes paths via `str(Path(database_path).resolve())` for non-`:memory:` paths,
ensuring relative and absolute paths for the same database file share the same `threading.Lock` instance and serialize properly.

The allowlist for the validator is this one table name (case-insensitive compare). A library query builds one target
and one statement per set.

### D3. Prompt inputs

The model sees the set's name, the visible columns with their types (from a trusted `DESCRIBE`, at most 200 columns, a
note when truncated), the SQL dialect, and the rules. It sees no row values and no document text, so document content
cannot steer SQL generation. When the set also has a correlatable vector store, the prompt adds one rule: include the
`id` column, unless the statement combines rows, as `SUM` and `COUNT` do. A total belongs to no single document, so
requiring its `id` would force one row per document instead of the total. Document class enrichment is out of scope.

Extracted fields are stored as text (`entity_<key>` columns, with `expand_extracted_data=true`), so the rules also tell the
model to remove thousands separators and use `TRY_CAST` before it calculates. A value that does not convert becomes `NULL`
and is left out of an aggregate, which the guide states. Without `expand_extracted_data` the fields are in one JSON column,
which SQL cannot read because the function list has no JSON functions.

Not every stored column is for a reader. `path`, `source_id`, `metadata` and `doc_id_hash` record how the flow handled a
file, `entities` repeats the extracted fields, and `name` is the file name, which models take for the name of a company.
The engine therefore puts a temporary view with the visible columns in front of the table. Leaving the others out of the
prompt only would not stop `SELECT *`. The view needs no change to the validated statement, because DuckDB finds temporary
objects first and the validator accepts no name with a schema. The few columns that describe the file carry a fixed
description. The meaning of an extracted field is only in its name, because the table does not store more.

Two things keep the model from inventing SQL. It does not see columns of nested types, such as chunks and embeddings,
because the validator accepts no function that reads them. And it may answer `NONE`: in a library every table gets the
same question, and most questions are about one set. Declining is recorded as `sql_not_applicable` and is not a failure.
The rules also ask for a match on the distinctive words of a name, because documents spell the same company in several
ways, and for the columns a reader knows a row by, because the `id` alone means nothing to the model that writes the answer.

### D4. The validator (gate 1)

`SqlValidator.validate(*, sql, allowed_table) -> ValidatedSql` parses with `sqlglot.parse(sql, read="duckdb")` and
enforces an allowlist. Anything not explicitly allowed is rejected, including unknown node types.

| Rule | Detail |
|---|---|
| One statement | Exactly one statement, and it is a pure `SELECT` (optionally with CTEs and set operations). Statement variants and extensions like `SELECT * INTO ...`, `EXPLAIN SELECT ...`, `SUMMARIZE ...`, and `COPY ... TO ...` are rejected. |
| Tables | Every relation is an unqualified reference to `allowed_table` or to a CTE defined in the same statement. Catalog or schema qualified names, `information_schema`, and `main.t` are rejected. A CTE named like the allowed table is rejected. String-literal table sources (e.g. `SELECT * FROM '/etc/passwd'` or `SELECT * FROM 'data.parquet'`) are rejected. |
| Table-valued functions | All rejected: `read_csv`, `read_parquet`, `read_text`, `glob`, `query`, `query_table`, `duckdb_*()`, `pragma_*()`, `sniff_csv`, `parquet_*()`, `range`, `generate_series`, and every other function in `FROM`. |
| Scalar, aggregate, window functions | Only a fixed in-code list: aggregates, string, numeric, date and time, `CAST`, `TRY_CAST`, `COALESCE`, `NULLIF`, `LOWER`, `UPPER`, `CASE`. Sensitive inspection/system functions such as `getenv()`, `current_setting()`, `version()`, and `duckdb_settings()` are rejected. Not configurable at runtime. |
| Other nodes | Subqueries over allowed tables are allowed. Unknown node types, parameters, `PRAGMA`, `SET`, `COPY`, `ATTACH`, `INSTALL`, `LOAD`, `CALL`, `EXPORT`, DDL and DML are rejected. |
| Recursion and size amplification | `WITH RECURSIVE` is rejected, since a recursive CTE can run unbounded until `max_memory` or the timeout. Functions that build output longer than their inputs by a caller-chosen size (`repeat`, `lpad`, `rpad`) are not on the function list. `max_memory`, `max_rows` and the timeout remain the backstop. |
| Output | The text that runs is `expression.sql(dialect="duckdb")` of the validated tree, never the model text. This removes parser differences between `sqlglot` and DuckDB from the trust boundary. The written text is validated once more, because `sqlglot` can write a quoted word back without its quotes: `extract("year FROM d), (SELECT ..." FROM d)` became a second subquery that way. |

A golden corpus (`tests/unit/core/retrieval/sql/golden_corpus.yaml`) lists accepted and rejected statements, grouped by
the rows above. A test fails if a rejection category in this table has no corpus entry. `sqlglot` is pinned in
`pyproject.toml`; a version bump runs the corpus.

### D5. The hardened connection (gate 2)

`SQLEnginePort` splits database operations into `describe()` and `execute()`. The file lock is **never held across LLM calls**:

1. **Describe phase:** `describe()` acquires a read-only connection via `DuckDBConnectionManager.get_connection(database_path, read_only=True, lock_timeout_seconds=...)`, runs a trusted `DESCRIBE` of the allowed table, and releases the connection and lock immediately before returning schema metadata to build the LLM prompt.
2. **LLM inference:** The LLM generates the SQL statement while no DuckDB lock is held.
3. **Execute phase:** Each attempt in the repair loop calls `execute()`, which inside `asyncio.to_thread`:
   - Acquires a fresh read-only connection with `lock_timeout_seconds`.
   - Hardens the connection: `SET temp_directory = ''`, `SET enable_external_access = false`, `SET autoinstall_known_extensions = false`,
     `SET autoload_known_extensions = false`, `SET max_memory = '<retrieval.sql.max_memory>'`,
     `SET threads = <retrieval.sql.threads>`, then `SET lock_configuration = true`, in that order so nothing can be
     undone afterwards (`max_memory` and `threads` are strictly validated against integer/memory string patterns at startup before interpolation).
   - Runs the validated statement and reads rows in chunks of at most 100 with `fetchmany`, stopping after `max_rows + 1` rows. Cell-level truncation is applied to each chunk before the next is read.
   - Releases the connection and lock upon completion or error.

A failure during hardening aborts the query (fail closed) and is reported as `sql_unavailable`. The validator rejecting `SET` is
defence in depth: even a statement that reached DuckDB could not change a locked setting.

**Experiment on DuckDB 2.0.1**, the pinned version, with temporary files:

- A `read_only=True` connection accepts all settings above in the stated order.
- After `SET lock_configuration = true`, `SET` and `RESET` of `enable_external_access`, `max_memory`, `threads`,
  `temp_directory` and `lock_configuration` fail with `InvalidInputException`.
- With external access off, `read_csv`, a file name in `FROM`, `ATTACH`, `COPY`, `INSTALL` and `LOAD` fail.
- The lock does not cover everything: `SET VARIABLE`, `SET schema`, `USE`, temporary tables and `duckdb_databases()`, which
  shows the file path, still run. Only the validator stops them.
- Closing the connection drops the settings, so other users of the file are not affected.
- An interrupt that arrives before a statement starts is lost, so the engine repeats it until the worker ends (D7).

**No temporary files.** The experiment showed that a query over `max_memory` writes table data to `<database>.tmp` next to
the database: 1.5 GB within 2 seconds at `max_memory = '64MB'`. `SET temp_directory = ''` turns that off, and the same query
then fails with `OutOfMemoryException` after 0.01 seconds and leaves no file. It must come first, because DuckDB refuses
to change the setting once external access is off. The price is that a legitimate sort or join that needs more than
`max_memory` fails with `sql_failed` instead of getting slower.

### D6. Locks

The manager lock is held for the life of the query, so retrieval and writers to the same file serialize.
`get_connection` gains a keyword-only `lock_timeout_seconds: float | None = None`. `None` keeps the current blocking
acquire. A number uses `lock.acquire(timeout=...)` and raises `DuckDBLockTimeoutError` (a `DocpipeException` subclass),
and the connection logic is otherwise unchanged. It also gains a keyword-only `quiet: bool = False`. With `quiet=True` the
manager logs no record that carries the database path or exception text (it skips the `Error with DuckDB connection`,
`Error closing connection`, and the path-bearing debug lines) and re-raises the exception unchanged. The default keeps
the existing logging for the other callers. Without it every failing generated statement would log the path and the raw
DuckDB message through `logger.exception`, and a conversion error can quote cell values. If the lock is not obtained in time, or DuckDB raises an `IOException`
because another process holds the file, SQL is `unavailable` for that request, the repair loop is not entered, and the
response is `partial` (or `error` if nothing else succeeded).

Because the default `document_sets.duckdb` also serves the asset API, data-card recording, and `document_set` writes, a
running retrieval query delays them for up to `timeout_seconds`. This is why SQL is opt-in and supported for a single
API process. At startup, when SQL is enabled and the data file path equals the path of either the `documentset_repository` or `documentlibrary_repository` DuckDB store, the
service logs one warning that names the trade-off. Snapshot mode is on the roadmap if this proves painful.

### D7. Deadline and cancel

`retrieval.sql.timeout_seconds` (default 15) bounds each statement. The coordinator waits on the worker with a timeout;
on expiry it calls `connection.interrupt()`, then waits up to `interrupt_grace_seconds` (default 5) for the worker to
return, because the file lock is released only when the worker closes the connection. Caller cancellation takes the
same path. An interrupted statement that stops within the grace period closes its connection and releases the lock before
the request returns. If the worker does not stop within the grace period, the request returns `sql_timeout` and an error is
logged, but the lock stays held until the worker ends. This is the one case where the lock can outlive a request, and
the grace bound plus `max_memory` and `threads` keep it small.

### D8. Rows and values

`max_rows` (default 1000) is a hard cap through `fetchmany(max_rows + 1)`. Extra rows are dropped, the note
`sql_rows_truncated` is recorded, and the response is `partial`. When 0 rows match, the SQL result item is returned with its columns, empty `rows` and its metadata, keeping `status="success"` when no other errors occur. Values are made JSON-safe (decimals as strings,
dates in ISO format, blobs replaced by a length marker). To prevent memory spikes when querying large text or vector columns,
individual cell values are bounded: strings exceeding 10,000 characters are truncated with a trailing marker, and array/list
elements are capped at 50 items. Truncation happens in Python after DuckDB hands a value over, so it bounds the response and
the retained rows, not the transient size of one cell: that is limited by `max_memory` inside DuckDB and, in Python, by the
chunk size times the stored cell size. Truncating inside SQL would need the column types and a rewrite of the validated
tree, and is left out. The result item carries `columns`, `rows`, and the executed statement. The statement
contains only the set's table name, which a viewer can already list.

### D9. Error handling and the repair loop

`engine_errors.py` maps exceptions to categories and keeps no text of the exception: the category and the exception class name are all that leave the engine.

| Category | Repairable | Client note |
|---|---|---|
| `syntax_error`, `missing_column`, `type_mismatch` | yes | after the last attempt: `sql_failed` |
| `rejected` (validator) | no | `sql_rejected` |
| `timeout`, `cancelled` | no | `sql_timeout` |
| `lock_timeout`, `unavailable` (IO, hardening) | no | `sql_unavailable` |
| anything else | no | `sql_failed` |

Only repairable errors reach the LLM correction call. The correction prompt holds the category, the rejected statement, and the column names and types from the earlier `DESCRIBE`, never any engine text. Path-scrubbing is not enough here: it removes file paths but leaves quoted cell values, and a `ConversionException` message quotes the value that failed to convert, which would break D3 (no row values reach the prompt) and the "Errors disclose nothing" requirement. A corrected statement therefore has the category to act on, such as a missing column or a type mismatch, and the schema to fix it against. The loop
runs at most `max_retries` correction attempts, that is `max_retries + 1` attempts in total (default 3) and makes no correction call after the last. A rejection never
triggers a correction, so a model cannot probe the validator by trial. Raw exception text is never returned in
responses, and tracebacks are not logged either: the SQL path opens connections in quiet mode (D6) and logs one record per
failure with the category and the exception class name only.

An empty result gets one second look. The model does not know the values, so it can look for a company among the buyers
although it is a vendor, and an answer built on that says that nothing exists. The second statement goes through the same
validator, and it replaces the first only when it finds rows. The risk is a loosened filter that turns a true "none" into a
wrong hit, so the prompt asks to keep every condition of the question, and the executed statement is in the result.

### D10. ACL

A protected set (phase 3 D4) is never queried by SQL, whatever `retrieval.sql.enabled` says. The note is the same
`acl_protected_store_skipped`. ACL state that is unknown (no card, or a card that does not record `propagate_source_acls`)
counts as protected, as in phase 3. A set the card marks unprotected is queried with no row filter. As in phase 3, there is
no per-library authorization: any viewer may read an unprotected set's rows.

### D11. Hybrid correlation and synthesis

For a set with both a SQL target and a correlatable vector store, SQL and vector searches run concurrently. Results are
ordered SQL before vector for that set. The synthesizer builds its context in two parts. SQL rows go in as a Markdown
table, bounded by `retrieval.synthesis.max_sql_rows` (default 50), and vector hits go in as chunks. Both are grouped by
document id where the SQL result has an `id` column. If the vector store is not correlatable, or SQL returned no `id`,
the two are returned side by side without a join. Row values and chunks are passed to the LLM as delimited data with an
instruction to ignore instructions inside them, which reduces, and does not remove, prompt injection from document text.

### D12. Configuration

```yaml
retrieval:
  sql:
    enabled: false
    timeout_seconds: 15
    interrupt_grace_seconds: 5
    lock_timeout_seconds: 5
    max_retries: 2
    max_rows: 1000
    max_memory: 512MB
    threads: 2
  synthesis:
    max_sql_rows: 50
```

The accessor from phase 3 validates bounds. An out-of-range value disables retrieval at startup.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| The validator misses a construct | Gate 2: read-only, no external access, no extensions, locked config. Golden corpus, fail-closed on unknown nodes, pinned `sqlglot`. |
| Parser differences between `sqlglot` and DuckDB | Only the re-serialized tree runs. |
| Reading other sets' tables in the shared file | Unqualified allowlist of one table, no table functions, no catalog names. |
| Lock contention blocks the asset API and ingestion | Opt-in, lock timeout, query timeout, single-process note, startup warning. Snapshot mode is on the roadmap. |
| A stuck statement keeps the lock | `interrupt()` plus a bounded grace wait, `max_memory`, `threads`. |
| Path, cell value, or schema leakage through errors | Category mapping that keeps no exception text, the correction prompt limited to category, statement and schema, generic codes only in responses, and quiet logging (D6, D9). |
| Prompt injection through rows or chunks | Rows and chunks never reach SQL generation. In synthesis they are delimited data. Residual risk is stated. |
| Forged attachment points at another file | The engine opens only the configured document set data path (D2). |
| Data exposure of unprotected sets | Documented. There is no per-library authorization on the platform. |
| Large result floods memory | `max_rows`, `max_memory`, chunked reads with value truncation per chunk, bounded synthesis context. A single very large stored cell is bounded only by its stored size (D8). |

## Migration

None. SQL is off by default. Rollback is `retrieval.sql.enabled: false` or a revert. The `lock_timeout_seconds`
parameter is optional, so the manager's existing callers are unchanged.

## Open questions

- Is a 15 second default statement timeout acceptable given that it holds the shared file lock? Chosen to keep the
  asset API usable. Easy to change.
- Should the startup warning also be shown by `readyz`? Assumed no: it is guidance, not a fault.
