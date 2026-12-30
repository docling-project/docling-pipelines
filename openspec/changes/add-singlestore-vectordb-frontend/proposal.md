# Proposal

## Why

The SingleStore vector database adapter (archived change `add-singlestore-vectordb-adapter`) is backend-only. The
VectorDB properties panel cannot yet select or configure the `singlestore` provider.

## What Changes

- Add `singlestore` to the VectorDB provider list in the properties panel, with connection controls (host, port,
  database, table name, user, password via `VaultInput`, SSL mode dropdown, CA bundle path), validation that blocks the
  feature-mapping tearsheet, and SingleStore distance metrics in the tearsheet.
- Delivered in the stacked frontend PR (branch `single_store_frontend`).

Frontend-only. No REST route, DTO or backend change.
