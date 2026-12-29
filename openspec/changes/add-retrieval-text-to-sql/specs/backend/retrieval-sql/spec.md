# Spec Delta

## Purpose

How the retrieval service answers from the DuckDB table of a document set: when a set is eligible, what the model sees, which SQL is allowed, how the query is executed safely, how locks, time, and rows are bounded, how errors are repaired or reported, how access-controlled sets are protected, and how SQL rows combine with vector hits. SQL retrieval is off by default. The HTTP contract is `backend/retrieval-api`, and vector search is `backend/retrieval-engine`.

## ADDED Requirements

### Requirement: SQL retrieval is opt-in
SQL retrieval SHALL run only when `retrieval.sql.enabled` is true and an inference LLM is configured. Otherwise a document set table SHALL be searched via vector stores only. The `sql_disabled` note is informational and SHALL NOT degrade status to partial or invalidate caching. Degrading SQL notes (e.g. `sql_failed`, `sql_timeout`, `sql_unavailable`) SHALL degrade status and prevent caching.

#### Scenario: Disabled by default
- **WHEN** `retrieval.sql.enabled` is not set and a document set has a DuckDB table
- **THEN** no SQL is generated, `status` is `success` when vector stores succeed, and the response remains cacheable

#### Scenario: No LLM configured
- **WHEN** `retrieval.sql.enabled` is true and no LLM is configured
- **THEN** no SQL is generated, the informational note `sql_disabled` is recorded, and `status` is not degraded

### Requirement: Eligible tables only
A document set SHALL be queried by SQL only when its storage attachment is a DuckDB table, its `database_path` equals the DuckDB path the document set data store is configured with, its table name is a valid identifier of an existing table, and no other document set writes to this table. Any other set SHALL be skipped with the note `sql_unsupported_backend` or `sql_target_invalid`.

#### Scenario: Other backend
- **WHEN** a set's attachment names a backend other than DuckDB
- **THEN** SQL is skipped with `sql_unsupported_backend`

#### Scenario: Foreign file path
- **WHEN** an attachment names a database path other than the configured one
- **THEN** that file is never opened and `sql_target_invalid` is recorded

#### Scenario: Set without its own table
- **WHEN** a document set does not have a table of its own
- **THEN** it is not queried and `sql_target_invalid` is recorded

### Requirement: Generation inputs hold no row data
The SQL prompt SHALL contain the set's name, the visible columns with their types and fixed descriptions, and generation rules, and SHALL NOT contain row values or document text. It SHALL list at most 200 columns. When the set has a correlatable vector store, the prompt SHALL also require the `id` column in the result, except for a statement that combines rows.

#### Scenario: Schema only
- **WHEN** SQL is generated for a set
- **THEN** the prompt holds column names, types, and descriptions and no cell values

#### Scenario: Correlation key requested
- **WHEN** the set also has a correlatable vector store
- **THEN** the prompt requires the `id` column, unless the statement combines rows

### Requirement: Visible columns
A statement SHALL read only the visible columns of the table, through a temporary view that the engine creates before it runs. Not visible are columns of nested types, `path`, `source_id`, `metadata`, and `doc_id_hash`, and `entities` when the extracted fields have their own columns. The column `name` SHALL be shown as `document_name`, unless the table has a column of that name.

#### Scenario: Every column selected
- **WHEN** a statement selects `*`
- **THEN** the result has the visible columns and neither chunks, embeddings, nor paths

#### Scenario: Hidden column requested
- **WHEN** a statement names `path`, also with the table's name or in a CTE
- **THEN** it fails as a missing column and can be corrected

#### Scenario: Fields in one JSON column
- **WHEN** the extracted fields have no columns of their own
- **THEN** `entities` stays visible

### Requirement: Questions the table cannot answer
The model SHALL be told that it may decline when the columns hold nothing that answers the question or a part of it. Then no statement SHALL run, and the informational note `sql_not_applicable` SHALL be recorded, which SHALL NOT degrade `status` or prevent caching.

#### Scenario: Question about another document set
- **WHEN** a library holds invoices and contracts, and the question asks for an invoice total
- **THEN** the contracts table can be declined, `status` stays `success`, and the rows of the invoices are returned

### Requirement: Validator accepts one read-only SELECT
The validator SHALL accept exactly one statement, a `SELECT` optionally with CTEs and set operations, whose relations are unqualified references to the target table or to CTEs of the same statement. It SHALL reject `WITH RECURSIVE`, DDL, DML, `PRAGMA`, `SET`, `COPY`, `ATTACH`, `INSTALL`, `LOAD`, `CALL`, `EXPORT`, multiple statements, catalog or schema qualified names, `information_schema`, other tables, and a CTE named like the target table.

#### Scenario: Plain select
- **WHEN** the statement is a single `SELECT` over the target table
- **THEN** it is accepted

#### Scenario: Other table
- **WHEN** the statement reads another table of the same DuckDB file
- **THEN** it is rejected and not executed

#### Scenario: Statement kinds
- **WHEN** the text contains `DROP`, `INSERT`, `COPY`, `ATTACH`, `PRAGMA`, `SET`, `SELECT INTO`, `EXPLAIN`, `SUMMARIZE`, `WITH RECURSIVE`, or two statements
- **THEN** it is rejected and not executed

#### Scenario: Qualified, shadowing, and file literal names
- **WHEN** the text uses `other_db.main.t`, `main.t`, `information_schema.tables`, a string literal path in FROM, or a CTE with the target table's name
- **THEN** it is rejected and not executed

### Requirement: Validator allowlists functions
The validator SHALL reject every table-valued function, and SHALL accept scalar, aggregate, and window functions only from a fixed list held in code: aggregates, string, numeric, date and time, `CAST`, `TRY_CAST`, `COALESCE`, `NULLIF`, `LOWER`, `UPPER`, and `CASE`. The list SHALL exclude functions that build output of a caller-chosen size. It SHALL reject any function or syntax node not on the list, and SHALL NOT be configurable at runtime.

#### Scenario: Table functions
- **WHEN** the text calls `read_csv`, `read_parquet`, `read_text`, `glob`, `query`, `query_table`, `duckdb_databases`, `pragma_table_info`, or `generate_series`
- **THEN** it is rejected and not executed

#### Scenario: Unknown or sensitive function
- **WHEN** the text calls `getenv`, `current_setting`, `version`, `repeat`, `lpad`, `rpad`, or a function that is not on the allowlist
- **THEN** it is rejected and not executed

#### Scenario: Unknown syntax
- **WHEN** the parser yields a node type the validator does not know
- **THEN** it is rejected and not executed

### Requirement: Only the validated tree is executed
The engine SHALL execute the SQL produced by re-serializing the validated tree, and SHALL NOT execute the model's text.

#### Scenario: Re-serialized text runs
- **WHEN** a statement is accepted
- **THEN** the executed text is the DuckDB serialization of the parsed tree

### Requirement: Validator regression corpus
A corpus of accepted and rejected statements SHALL exist in the repository and SHALL run in the unit test suite. Every rejection rule in this capability SHALL have at least one corpus entry.

#### Scenario: Corpus covers every rule
- **WHEN** the unit tests run
- **THEN** a rejection rule without a corpus entry fails the run

### Requirement: Hardened connection
Every SQL execution SHALL use a read-only connection obtained through the shared connection manager. Before any model-generated SQL runs, the engine SHALL disable temporary files, disable external access and extension auto-install and auto-load, set the memory and thread limits, and lock the configuration, in that order. If any of these steps fails, the query SHALL NOT run.

#### Scenario: Settings applied first
- **WHEN** a statement is executed
- **THEN** temporary files and external access are off, extensions cannot load, limits are set, and the configuration is locked before it runs

#### Scenario: Memory limit exceeded
- **WHEN** a statement needs more memory than `retrieval.sql.max_memory`
- **THEN** it fails with `sql_failed` and no row data is written to disk

#### Scenario: Settings cannot be undone
- **WHEN** a statement tries to turn external access back on or unlock the configuration
- **THEN** it is rejected by the validator, and the locked configuration would refuse it if it ran

#### Scenario: Hardening fails
- **WHEN** applying a setting fails
- **THEN** the statement is not executed and the note `sql_unavailable` is recorded

### Requirement: Bounded lock wait
The engine SHALL wait at most `retrieval.sql.lock_timeout_seconds` for the per-file lock. When the lock is not obtained in time, or another process holds the file, SQL SHALL be unavailable for that request, no correction call SHALL be made, and the note `sql_unavailable` SHALL be recorded. The manager's optional lock timeout SHALL leave existing callers unchanged.

#### Scenario: Lock busy
- **WHEN** the lock is held longer than `lock_timeout_seconds`
- **THEN** SQL is skipped with `sql_unavailable` and the vector results are still returned

#### Scenario: Other process holds the file
- **WHEN** DuckDB reports an I/O error because another process holds the file
- **THEN** SQL is skipped with `sql_unavailable` and the message contains no path

#### Scenario: Existing callers
- **WHEN** the manager is called without a lock timeout
- **THEN** it blocks until the lock is free, as before

### Requirement: Shared file warning
When SQL retrieval is enabled and the document set data file is also used by the asset repositories, the service SHALL log one warning at startup that retrieval queries hold the file lock and can delay asset and ingestion writes.

#### Scenario: Shared default file
- **WHEN** SQL is enabled and the default shared DuckDB file is in use
- **THEN** one warning is logged at startup

### Requirement: Deadline and cancellation
Each statement SHALL be limited to `retrieval.sql.timeout_seconds`. On expiry or caller cancellation the engine SHALL interrupt the running statement, wait up to `interrupt_grace_seconds` for it to stop, and record the note `sql_timeout`.

#### Scenario: Statement ends within the grace period
- **WHEN** an interrupted statement stops within `interrupt_grace_seconds`
- **THEN** the connection is closed, the lock is released, and `sql_timeout` is recorded

#### Scenario: Statement outlasts the grace period
- **WHEN** an interrupted statement does not stop within `interrupt_grace_seconds`
- **THEN** the request still returns `sql_timeout` and an error is logged, and the lock is released when the worker ends

#### Scenario: Statement exceeds the deadline
- **WHEN** a statement runs longer than the timeout
- **THEN** it is interrupted and `sql_timeout` is recorded

#### Scenario: No correction after timeout
- **WHEN** a statement times out
- **THEN** no correction call is made

### Requirement: Row cap
The engine SHALL return at most `retrieval.sql.max_rows` rows. Extra rows SHALL be dropped, the note `sql_rows_truncated` SHALL be recorded, and `status` SHALL be `partial`.

#### Scenario: Truncation
- **WHEN** a statement would return more rows than the cap
- **THEN** only the cap is returned and `sql_rows_truncated` is recorded

### Requirement: Bounded self-correction
On a repairable error (syntax, missing column, type mismatch) the engine SHALL ask the LLM for a corrected statement, at most `retrieval.sql.max_retries` times (`max_retries + 1` attempts in total), never after the final attempt. The correction prompt SHALL hold only the error category, the rejected statement, and the `DESCRIBE` column names and types, and no engine exception text. Other errors SHALL NOT trigger a correction. After the final failure the note `sql_failed` SHALL be recorded.

#### Scenario: Repair succeeds
- **WHEN** the first statement has a binder error and the corrected one runs
- **THEN** the rows are returned and `status` is not degraded by the retry

#### Scenario: Retries exhausted
- **WHEN** every attempt fails with a repairable error
- **THEN** the note `sql_failed` is recorded and the vector results are still returned

#### Scenario: Correction prompt carries no engine text
- **WHEN** a generated statement fails with a conversion error whose engine message quotes a cell value and an absolute path, and the failure is repairable
- **THEN** the correction prompt contains the category, the statement, and the `DESCRIBE` column names and types, and contains neither the engine message nor the cell value nor the path

#### Scenario: Rejection is final
- **WHEN** the validator rejects a statement
- **THEN** no correction call is made and `sql_rejected` is recorded

### Requirement: Second look at an empty result
When a statement runs and no row matches, or its only row holds nothing but NULL or 0, the engine SHALL ask the LLM once to check the filters, unless `retrieval.sql.max_retries` is 0. The prompt SHALL hold the question, the statement, and the visible columns, and SHALL ask to keep every condition of the question. The empty result SHALL stand unless the second statement passes the validator, runs, and finds rows.

#### Scenario: Name in another column
- **WHEN** a statement looks for a company in the buyer column and finds nothing, and the corrected one finds rows in the vendor column
- **THEN** the rows and the statement of the second query are returned

#### Scenario: Nothing to find
- **WHEN** the second statement is the same, is rejected, fails, or finds nothing either
- **THEN** the first statement is returned with its empty rows and `status` is not degraded

### Requirement: Errors disclose nothing
Responses, notes, telemetry attributes, the correction prompt, and server logs SHALL NOT contain file paths, host names, driver tracebacks, raw engine messages, or cell values. A failing statement SHALL be logged as one record holding the error category and the exception class name only.

#### Scenario: I/O error with a path
- **WHEN** DuckDB raises an error whose message contains an absolute file path
- **THEN** the path appears in no response, note, telemetry attribute, prompt, or log record

#### Scenario: Failing statement leaves no trace in logs
- **WHEN** a generated statement fails with a conversion error that quotes a cell value, and the failure is repairable
- **THEN** no log record contains the database path, the engine message, a traceback, or the cell value, and one record names the category and the exception class

### Requirement: Generic note codes
Responses SHALL carry only the generic note codes `acl_protected_store_skipped` (defined by `backend/retrieval-engine`), `sql_disabled`, `sql_not_applicable`, `sql_unsupported_backend`, `sql_target_invalid`, `sql_rejected`, `sql_timeout`, `sql_unavailable`, `sql_failed`, and `sql_rows_truncated`.

#### Scenario: Failure note
- **WHEN** a generated statement fails with an error that is not repairable
- **THEN** the response carries `sql_failed` and no other text about the failure
### Requirement: Access-controlled sets are never queried by SQL
SQL SHALL NOT be run for an ACL-protected document set, whatever `retrieval.sql.enabled` is. The note `acl_protected_store_skipped` SHALL be recorded. A set is protected unless its data card records `propagate_source_acls` false, so a set with no card, or a card with a null `propagate_source_acls`, is protected.

#### Scenario: Protected set
- **WHEN** a protected set has a DuckDB table and SQL is enabled
- **THEN** no SQL is generated and `acl_protected_store_skipped` is recorded

#### Scenario: Unprotected set
- **WHEN** the card records `propagate_source_acls` false
- **THEN** SQL may run

#### Scenario: Unknown ACL state
- **WHEN** the set has no data card, or the card does not record `propagate_source_acls`
- **THEN** the set is treated as protected, no SQL is generated, and `acl_protected_store_skipped` is recorded

### Requirement: SQL result item
A successful statement SHALL produce one result with `source` `sql`, `data` holding `columns` and `rows`, and `metadata` holding `document_set_ids`, a list, and the executed statement. Values SHALL be JSON-safe, binary values SHALL be replaced by their length, long strings SHALL be truncated with a marker, and array elements SHALL be bounded.

#### Scenario: Rows returned
- **WHEN** a statement returns rows
- **THEN** the result has `source` `sql`, the columns, and the rows

### Requirement: Hybrid results and correlation
For a set with both a SQL target and vector stores, SQL and vector searches SHALL run concurrently and the SQL result SHALL precede the vector results for that set. When a store is correlatable and the SQL result has an `id` column, the synthesized context SHALL group SQL rows and vector hits by document id. Otherwise they SHALL be returned side by side.

#### Scenario: Concurrent hybrid
- **WHEN** a set has a SQL target and a vector store
- **THEN** both run concurrently and the SQL result is first for that set

#### Scenario: Joined context
- **WHEN** an LLM is configured, the store is correlatable, and the SQL rows include `id`
- **THEN** the context groups SQL rows and vector hits by document id

#### Scenario: Total over a correlatable set
- **WHEN** the question asks for a total and the set has a correlatable vector store
- **THEN** the total is returned without an `id` column, and the SQL and vector results are given side by side without a join

#### Scenario: Not correlatable
- **WHEN** the vector store is not correlatable
- **THEN** the results are returned without a join

### Requirement: Failure containment
A SQL failure SHALL NOT fail a request. Vector results SHALL still be returned with `status` `partial`, and `status` SHALL be `error` only when every attempted store failed.

#### Scenario: SQL fails, vector succeeds
- **WHEN** SQL fails and the vector search returns hits
- **THEN** the hits are returned and `status` is `partial`
