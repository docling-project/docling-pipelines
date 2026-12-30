# Tasks

All groups are pull request 4, on top of the provider pull request of `add-chroma-vectordb-adapter`. "D" numbers refer to `design.md`, and quoted names to requirements in the spec.

## 1. Dependencies and configuration

- [ ] 1.1 `[backend]` Add the `chroma-persistent` extra (`chromadb==1.5.9`) to `pyproject.toml` and `slim/pyproject.toml`, and declare it as conflicting with `chroma` (D1)
- [ ] 1.2 `[backend]` Regenerate `uv.lock` and `slim/uv.lock`, check that no existing package changes version, and list the new packages with their licences in the pull request
- [ ] 1.3 `[backend]` Add `persistent` and `persist_directory` to `ChromaConfig`, and the root environment variable. Test "Persistent mode configuration"

## 2. Client lifecycle

- [ ] 2.1 `[backend]` Add directory confinement (D2). Test "Directory confinement" and "Root directory and permissions", and check that a rejected path creates nothing
- [ ] 2.2 `[backend]` Open and close embedded clients under one lock (D3), with the package check
- [ ] 2.3 `[backend]` Test "Persistent mode dependency" and "Shared embedded client"

## 3. Enrichment, lineage and docs

- [ ] 3.1 `[backend]` Handle a missing directory in enrichment, and add the lineage name. Test "Persistent mode enrichment and lineage"
- [ ] 3.2 `[backend]` Add the run and validation warnings and test "Persistent mode limits", document the mode, its limits, the advisories and the conflict between the extras, and add the environment variable to the docs

## 4. Verification

- [ ] 4.1 `[backend]` Run the Chroma unit tests, ruff, mypy and pre-commit
- [ ] 4.2 `[backend]` Run `openspec validate add-chroma-persistent-mode --strict`
- [ ] 4.3 `[backend]` Run an end-to-end flow with the full package: ingest, re-ingest, 10 parallel micro-batches on one directory, and a prepared store with an embedding function, which must be rejected without building it
- [ ] 4.4 `[backend]` Get the security acceptance described in the proposal. This blocks the merge
