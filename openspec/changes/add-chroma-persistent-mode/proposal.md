# Proposal

## Why

Issue [#928](https://github.com/docling-project/docling-pipelines/issues/928) also asks for Chroma's persistent mode, in which Chroma runs inside the pipeline process and stores data in a local directory. It suits local development and small single-machine jobs, because no server is needed.

It is delivered as the last pull request of the Chroma stack, on top of `add-chroma-vectordb-adapter`. It is a separate change because it needs the full `chromadb` package, which has open security advisories. **A security review must accept that package before this change merges.** Server and Cloud support does not depend on the outcome.

## What Changes

All changes are **backend-only**: the Chroma storage adapter of the `vectordb` operator. No REST route changes.

- `connection_type: "persistent"` and a `persist_directory` field for the Chroma provider.
- A `chroma-persistent` extra with the full `chromadb` package, which conflicts with the `chroma` extra.
- Directories limited to one configured root, `DOCPIPE_CHROMA_PERSIST_ROOT`.
- One process-wide lock around opening and closing embedded clients.
- Lineage naming, tests and docs for the new mode.

## Capabilities

### New Capabilities
- `backend/vectordb-chroma-persistent`: configuration, directory rules, client lifecycle and limits of the embedded mode.

### Modified Capabilities
- None. `backend/vectordb-chroma` leaves room for connection types that another Chroma capability defines, and this change defines one.

## Conditions for merging

A security reviewer must record all of these:

- An exception for the four advisories, with an owner, an expiry date, and a new review when a fixed version appears.
- The result of the test that a prepared local store with an embedding function is rejected without building it.
- Acceptance of the new packages and their licences.
- Acceptance that the mode is for single-user setups.

## Non-goals

- In-memory mode.
- Separating flow authors from each other below the root.
- Sharing one directory between processes or machines.
- Making persistent mode a production recommendation. Chroma describes it as intended for local development and testing.
- Reading directories created by other Chroma versions.

## Impact

- **Dependencies**: `chromadb` 1.5.9 has four open advisories listed on PyPI (CVE-2026-45829, CVE-2026-45830, CVE-2026-45831, CVE-2026-45833), with no fixed version. They describe a running Chroma server, which this mode does not start. Dependency scanners will still report them, because the lock files contain the package, so a security review is needed before merge.
- **Installation**: `uv sync --all-extras` stops working, because the two Chroma extras conflict. Nothing in the repository uses it. `pip` does not enforce the conflict, so the docs state it.
- **Isolation**: users of the `chroma` extra do not install the full package.
- **Order**: pull request 4 of 4. It targets the branch of pull request 3.
