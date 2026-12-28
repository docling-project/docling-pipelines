# Tasks

Prerequisite: `add-retrieval-service` is implemented (config accessor, `SearchService`, `Synthesizer`, job queue,
`LLMInferencePort` bridge).

Each task is at most 2 hours and ordered by dependency.

## 1. Foundations

- [x] 1.1 [backend] Add keyword-only `lock_timeout_seconds: float | None = None` and `quiet: bool = False` to `DuckDBConnectionManager.get_connection` (with `quiet=True` it logs nothing that carries the database path or exception text, and re-raises unchanged; default behaviour and logs are unchanged), path normalization (`str(Path(database_path).resolve())` for non-`:memory:` paths) in `_get_file_lock`, and `DuckDBLockTimeoutError`. Verify: unit tests for blocking default, success within the timeout, relative/absolute path lock sharing, a timeout while another thread holds the lock, and a `caplog` test that a failing query in quiet mode logs no record containing the path or the error message while the default mode still logs it.
- [x] 1.2 [backend] Add the `retrieval.sql` block and `synthesis.max_sql_rows` to `docling-pipelines-config.yaml.example` and extend the config accessor with defaults and bounds. Verify: unit tests for defaults, an out-of-range value disabling retrieval, and SQL disabled when no LLM is configured.
- [x] 1.3 [backend] Add SQL domain models and ports (`SqlTableTarget`, `SqlErrorCategory`, `SQLEnginePort`, `CancelHandle`, `SqlTargetSourcePort`) and update `api/dto/retrieval_dto.py` with SQL result items and notes. Verify: `uv run mypy src/docpipe/core/retrieval/domain` passes.

## 2. Validator

- [x] 2.1 [backend] Implement `SqlValidator` statement and table rules with an explicit `sqlglot` AST allowlist (rejecting non-function AST tokens such as `CURRENT_USER`, `CURRENT_SCHEMA`, `CURRENT_CATALOG`, `PIVOT`, `UNNEST`, `VALUES`): one `SELECT`, CTEs, unqualified target table, rejection of qualified names, other tables, string-literal table sources (e.g. `SELECT * FROM '/etc/passwd'`), shadowing CTEs, and `WITH RECURSIVE`, and non-SELECT/extended statements (`SELECT INTO`, `EXPLAIN`, `SUMMARIZE`, `COPY`). Verify: unit tests for each rule.
- [x] 2.2 [backend] Add the function rules: reject all table-valued functions, accept only the fixed function list, reject sensitive/inspection functions (`getenv`, `current_setting`, `version`), keep `repeat`, `lpad` and `rpad` off the list, and reject unknown nodes. Verify: unit tests including `read_csv`, `query_table`, `duckdb_databases`, `pragma_table_info`, `generate_series`, `repeat`, and an unknown/sensitive function.
- [x] 2.3 [backend] Return the re-serialized statement and add the golden corpus with the test that every rejection rule has an entry. Verify: `uv run pytest tests/unit/core/retrieval/sql -q` passes and removing one corpus category makes the coverage test fail.

## 3. Engine

- [x] 3.1 [backend] Implement `engine_errors.py`: exception to category mapping that keeps no exception text. Add one log helper that writes a single record with the category and the exception class name only. Verify: unit tests for each category, that the mapping result carries no message (a message with an absolute path, POSIX and Windows style, and a quoted cell value leaves nothing behind), and for the helper's record.
- [x] 3.2 [backend] Implement `DuckDBSqlEngine` connection handling: manager access with lock timeout and `quiet=True`, strict startup validation of `max_memory` and `threads` before `SET` execution, splitting `describe()` and `execute()` so locks are never held across LLM calls, ordered hardening `SET`s, fail closed on a setting failure. First run a short experiment on the pinned DuckDB version and record the result in `design.md` D5: after `SET lock_configuration = true`, `enable_external_access`, `max_memory`, `threads` and `temp_directory` cannot be changed, and `read_only=True` plus these settings are accepted in the stated order. Verify: tests on a temp DuckDB file that external access is off, `read_csv` of a temp file fails even without the validator, and a locked setting cannot be changed.
- [x] 3.3 [backend] Add the row cap with chunked `fetchmany` (chunks of at most 100, stop after `max_rows + 1` rows), per-cell value truncation applied to each chunk (string length and array bounds), and JSON-safe value conversion. Verify: unit tests for row truncation, chunked reads that stop early, cell truncation, decimals, dates, and blobs.
- [x] 3.4 [backend] Add the deadline: worker thread, `interrupt()`, grace wait, lock release. Verify: a test with a long-running query that is interrupted and stops within the grace period (lock free on return), a test with a worker that outlasts the grace period (`sql_timeout` returned, a log record with the category and class only, lock free once the worker ends), and a cancelled request taking the same path.
- [x] 3.5 [backend] Implement `AttachmentTargetSource` and the eligibility rules (backend type, configured path, identifier, existing table). Verify: unit tests for each rejection, including a forged path.

## 4. Retrieval

- [x] 4.1 [backend] Implement `SqlRetriever` prompt building from column names and types (200 column cap, correlation rule). Verify: unit tests that the prompt contains no row values and requires `id` only for a correlatable set.
- [x] 4.2 [backend] Implement the validate-execute-repair loop with the error table, fail-fast categories, and generic notes. The correction prompt is built from the category, the rejected statement, and the `DESCRIBE` column names and types only, never from exception text. Verify: unit tests for repair success, retries exhausted, no call after the final attempt, and no correction for rejection, timeout, and unavailable, plus a test that captures the correction prompt for a failure whose engine message has an absolute path and a quoted cell value and asserts the prompt contains neither, and a `caplog` test with the same failure where no log record contains the path, the cell value, the database path, or a traceback.
- [x] 4.3 [backend] Wire SQL into `SearchService` and `TargetPlanner`: opt-in gating, ACL skip (including an unknown ACL state, meaning no card or a card without `propagate_source_acls`, which counts as protected), concurrent SQL and vector, result ordering, status rules. Verify: unit tests for disabled, protected, unknown ACL state, hybrid order, SQL failure with vector success, and all-failed `error`.
- [x] 4.4 [backend] Extend `Synthesizer` with the SQL Markdown table, `max_sql_rows`, grouping by document id, and delimited data wording. Verify: unit tests for joined, not correlatable, no `id` column, and the row bound.
- [x] 4.5 [backend] Add the startup shared-file warning to `RetrievalServiceFactory`, inspecting both `documentset_repository` and `documentlibrary_repository` when type is `duckdb`. Verify: a log capture test for shared and separate files.
- [x] 4.6 [backend] Leave nested columns out of the prompt, let the model decline a question the table cannot answer (`sql_not_applicable`), and add rules for names and for readable columns. Verify: unit tests for a declined question, its status, and a table with JSON columns.
- [x] 4.7 [backend] Show statements only the visible columns through a temporary view, with `name` as `document_name` and descriptions for the columns of the file. Verify: engine tests with `SELECT *`, hidden columns, quoted names and a CTE named like the table.
- [x] 4.8 [backend] Let the model check its filters once when a statement finds nothing. Verify: unit tests for a corrected filter, an unchanged statement, a failing second statement, and `max_retries: 0`.

## 5. Docs

- [x] 5.1 [backend] Extend `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`: enabling SQL, the validator and connection gates, the lock trade-off and single-process limit, the unknown-ACL behaviour, the `max_retries` meaning, note codes, and limits. Verify: links are relative and fences have language tags.

## 6. Validation

- [x] 6.1 [backend] `uv run ruff check --fix .`
- [x] 6.2 [backend] `uv run mypy .`
- [x] 6.3 [backend] `uv run pytest tests/unit/core/retrieval tests/unit/utils/duckdb -q`
- [x] 6.4 [backend] `openspec validate add-retrieval-text-to-sql --strict`
