# Tasks

Groups 1-4 are pull request 2 (storage engine), and groups 5-7 are pull request 3 (provider). "D" numbers refer to `design.md`, and quoted names to requirements in `specs/backend/vectordb-chroma/spec.md`.

## 1. Dependencies and constants

- [x] 1.1 `[backend]` Add the `chroma` extra (`chromadb-client==1.5.9`) to `pyproject.toml` and `slim/pyproject.toml`, and `chromadb` to the mypy ignore lists (D1)
- [x] 1.2 `[backend]` Regenerate `uv.lock` and `slim/uv.lock`, and check that no existing package changes version
- [x] 1.3 `[backend]` Add `CHROMA` and the Chroma configuration keys to `OperatorConstants.VectorDB`, and `chroma/constants.py`
- [x] 1.4 `[backend]` List every new package with its licence in the pull request, and check that the `chroma` extra, which brings OpenTelemetry packages, does not turn telemetry on

## 2. Configuration, client and pool

- [x] 2.1 `[backend]` Add `ChromaConfig` with field and cross-field validation, `SECRET_FIELDS` (D13), and the mapping and unsupported-input checks (D12). Test every scenario in "Chroma connection settings", "Tenant and database", "Token authentication", "Chroma collection settings", "Chroma write settings", "Configuration error reporting", "Unsupported inputs" and the validation scenarios of "Credential protection"
- [x] 2.2 `[backend]` Add `client.py`: isolated settings (D5), bounded connecting and complete closing (D4). Test "Configuration isolation" and "Bounded connection and requests", with a local server that stalls at each step
- [x] 2.3 `[backend]` Add error classification (D8), redaction and `DocpipeException` mapping. Test each class, a 413 raised as a plain `Exception`, and a server error that echoes the key
- [x] 2.4 `[backend]` Add client sharing, retirement, idle close, exit and fork handling to `client_pool.py` (D6)
- [x] 2.5 `[backend]` Add the request limiter and `DOCPIPE_CHROMA_MAX_CONNECTIONS` to `client_pool.py` (D6)
- [x] 2.6 `[backend]` Test every scenario in "Shared connection pool", "Shared client lifetime" and "Limit on concurrent requests", exit, and that a failed connect returns its slot. Use an injected clock and barriers instead of sleeping

## 3. Collection lifecycle

- [x] 3.1 `[backend]` Add the index manager: exists, get-or-create, the embedding-function check (D11), metric and dimension validation from the raw settings
- [x] 3.2 `[backend]` Test every scenario in "Collection lifecycle" and "Stored embedding functions are never run"

## 4. Batch processing

- [x] 4.1 `[backend]` Add record mapping: IDs (D2), document text (D10), metadata conversion, vector checks. Test "Record identity", "Chunk text storage", "Metadata mapping", "Metadata value types" and "Record checks before sending"
- [x] 4.2 `[backend]` Add removal of duplicate IDs and lazy batches limited by count and bytes (D8). Test "Bounded batches"
- [x] 4.3 `[backend]` Add writes with retries, splitting and stop conditions (D8). Test "Isolation of rejected records", "Retry of temporary failures" and "Stop on persistent failures", including request counts
- [x] 4.4 `[backend]` Add grouped lookup (D3), deletion (D9), count and query by name. Test "Stale chunk lookup and deletion", "Deletion failures are raised" and "Query by document name"
- [x] 4.5 `[backend]` Add contract tests with the real package, run in CI, and opt-in ones with a server: a stored embedding function is rejected and never built (D11), private SDK names (D4), settings that ignore the environment (D5), null clears a value, grouped lookup and paging, ten threads on one client, and a stalled request that does not block the others
- [x] 4.6 `[backend]` Verify pull request 2: unit tests, coverage of at least 80% for the new package, ruff, mypy, pre-commit, and the tests of 4.5 with their output in the pull request

## 5. Adapter, operator, enrichment and lineage

- [x] 5.1 `[backend]` Add `ChromaAdapter`, which validates its configuration before connecting. Test through the operator that unsupported inputs fail before the soft-delete cleanup, that they are reported with an unresolved secret reference, and the modified "Input table contract"
- [x] 5.2 `[backend]` Register the provider, its schema and its secret fields in `VectorDBOperator`. Test "Chroma provider registration" with and without the package
- [x] 5.3 `[backend]` Add resource metadata and route it in `VectorDBMetadataFetcher`. Test "Chroma flow enrichment"
- [x] 5.4 `[backend]` Add the lineage naming rule. Test "Chroma lineage naming"
- [x] 5.5 `[backend]` Add the secrets conformance case, a test for a host outside `allowed_destinations`, and a stand-in for the missing package
- [x] 5.6 `[backend]` Test through the operator that a failed soft-delete cleanup rolls back and fails the node, and that a failed stale cleanup only warns (D9)

## 6. Documentation and sample flow

- [x] 6.1 `[backend]` Update `docs/reference/OPERATORS.md`, `docs/operators/vectordb/vectordb_readme.md`, the secrets and Vault guides, and the provider lists in `README.md` and `docs/README.md`. Cover the proxy requirement for credentials, collections with embedding functions, proxy variables, `DOCPIPE_CHROMA_MAX_CONNECTIONS`, distributed runs, tuning and known limits
- [x] 6.2 `[backend]` Add `sample_flows/vectordb/chroma_integration.json` and a test for it

## 7. Verification

- [x] 7.1 `[backend]` Run the vectordb, secrets conformance and lineage unit tests, ruff, mypy and pre-commit
- [x] 7.2 `[backend]` Run a full pipeline against a real server: create, re-ingest a shorter document, parallel micro-batches
- [x] 7.3 `[backend]` Run the benchmark (50,000 chunks of 768 dimensions; batch sizes 100, 200 and 500; 1, 4 and 10 micro-batches), and confirm or change the default batch size. Done at 50,000 chunks for 10 writers and for 4 writers with 200 and 500, and at 5,000 chunks for all nine cases: changed from 200 to 500
- [x] 7.4 `[backend]` Check that every spec scenario has a test, and run `openspec validate add-chroma-vectordb-adapter --strict`
- [x] 7.5 `[backend]` Test Chroma Cloud if an account is available. Otherwise state in the docs that it is untested
