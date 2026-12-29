# Proposal

## Why

Many document sets hold structured data that vectors answer poorly: extracted tables, form fields, totals, dates.
Questions such as "which invoices over 10,000 are overdue" need a query, not a nearest-neighbour search. The
`document_set` operator already stores each document set as a DuckDB table, and phase 3 (`add-retrieval-service`)
already answers questions from vector stores. This change lets the retrieval service also answer from the DuckDB
table, by having an LLM write a read-only SQL query that is checked, run in a locked-down connection, and returned
next to the vector hits.

This is phase 4 of a four-change stack and the riskiest one: it executes model-generated SQL inside the API process,
against a DuckDB file that also holds other document sets, the asset metadata, and the data cards. It is a separate
change so that its trust boundary, limits, and failure handling get their own focused review, and so that phase 3 can
ship without it.

## What Changes

- **SQL retrieval for a document set.** When a document set has a DuckDB table, retrieval can generate one `SELECT`
  from the table's column names and types, validate it, run it, and return the rows as a `sql` result. A bounded
  self-correction loop repairs syntax and binding errors. Off by default and gated by `retrieval.sql.enabled`.
- **A validator that is the first of two gates.** An allowlist built on `sqlglot`: exactly one `SELECT`, only the
  target table or CTEs of the same statement, no table-valued function, no catalog or schema qualified name, only
  functions from a fixed list, and unknown syntax rejected. The text that runs is the re-serialized validated tree,
  never the model's text. A golden corpus of accepted and rejected statements keeps the allowlist honest.
- **A locked-down connection as the second gate.** Because the validator alone must not be the only defence, every
  retrieval connection is opened read-only through the existing `DuckDBConnectionManager`, then set to
  `enable_external_access = false`, no extension auto-install or auto-load, bounded memory and threads, and
  `lock_configuration = true`, all before any model-generated SQL runs.
- **Lock handling.** The manager gains an optional lock timeout. Retrieval waits at most `lock_timeout_seconds` for the
  per-file lock and otherwise marks SQL unavailable for that request. A startup warning is logged when SQL retrieval
  shares a DuckDB file with the asset API and ingestion, which it does by default.
- **Deadline and cancel.** A per-query timeout interrupts the running statement, waits for the worker to stop, and so
  releases the file lock.
- **Safe errors.** Engine errors are classified into repairable and not repairable, and only the category (never the
  engine message) reaches the correction prompt, the logs, and clients, which see generic note codes.
- **Fail-closed ACL.** SQL is never run for an ACL-protected document set, because a DuckDB table cannot enforce
  per-row ACLs.
- **Hybrid correlation.** When a set has both a SQL table and a correlatable vector store, the SQL prompt asks for the
  `id` column, which the vector index stores as its `document_id`, and the synthesizer groups SQL rows and vector hits
  by document id.
- **Docs.** A section in `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`, including the lock trade-off.

**Layers affected:** backend-only. Adds to `src/docpipe/core/retrieval/` and makes one backward-compatible change to
`src/docpipe/utils/duckdb/connection_manager.py`. No new route, no frontend, BFF, or Redux changes.

**Affected REST routes:** none added. The existing search routes may return `sql` results.

**Affected operators:** none.

**Affected storage adapters:** read-only use of the DuckDB document set store. `DuckDBConnectionManager.get_connection`
gains an optional keyword-only `lock_timeout_seconds` (default `None`, current blocking behaviour) and `quiet` (default
`False`, current logging), so the SQL path logs no database path or engine message.

## Capabilities

### New Capabilities

- `backend/retrieval-sql`: eligibility of a document set table, SQL generation inputs, the validator allowlist, the
  hardened connection, lock handling, deadline and cancel, row cap, self-correction, error handling, fail-closed ACL
  behaviour, and hybrid correlation with vector hits.

### Modified Capabilities

- `backend/retrieval-api`: allows `source: "sql"` result items in query responses and declares informational SQL note codes.
- `backend/retrieval-engine`: integrates SQL retrieval with target planning, synthesizer correlation, and cache validity rules.

## Dependencies

Implementable only after `add-retrieval-service` (the service, the job queue, the cache, the synthesizer, the config
accessor) and, through it, phases 1 and 2. SQL retrieval needs `retrieval.llm` configured; without an LLM it is off.

## Non-goals

- **Snapshot mode.** A table-scoped read-only copy would remove lock contention but adds file permissions, cleanup,
  staleness rules, and a disk footprint. It waits until contention is observed in practice (roadmap in
  `add-retrieval-service/design.md`).
- **Per-row ACLs on DuckDB.** Impossible with the current storage. Protected sets are skipped.
- **Entity tables and non-DuckDB backends.** Only a DuckDB document set table is queried. A set whose data lives
  elsewhere is skipped with a generic note.
- **Document class enrichment, `column_values`, `find_documents`, literal checks.** Prompts use column names and types
  only. These helpers also read data and need their own ACL and limit review.
- **Writes of any kind.** Retrieval never creates, alters, or deletes anything.
- **A SQL console.** Clients cannot submit SQL. Only the model's query is run, only after validation.
- **Cross-set joins.** One statement reads one set's table. A library query runs one statement per set.

## Impact

- New: `core/retrieval/application/{sql_validator,sql_retriever}.py`, `core/retrieval/adapters/sql/`, domain models and
  ports for SQL, tests under `tests/unit/core/retrieval/sql/` including a golden corpus.
- Changed: `src/docpipe/utils/duckdb/connection_manager.py` (optional lock timeout),
  `docling-pipelines-config.yaml.example` (`retrieval.sql`), `docs/guides/RETRIEVAL_SERVICE_GUIDE.md`, and the phase 3
  synthesizer (SQL rows in context).
- Operational: with SQL enabled, one retrieval query holds the per-file lock of `document_sets.duckdb` for up to
  `timeout_seconds`, which can delay the asset API and ingestion writes to that file. This is documented and warned
  about at startup. It is supported for a single API process.
