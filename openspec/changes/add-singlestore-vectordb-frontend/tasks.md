# Tasks

## 1. Frontend Properties Panel

- [ ] 1.1 [frontend] In `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/constants.ts`, add `SINGLESTORE: 'singlestore'` to `VECTORDB_PROVIDERS` and add its `PROVIDER_CONFIG_MAP` entry with table/index defaults and distance metrics.
- [ ] 1.2 [frontend] Create `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/providers/singlestore/`:
  - `SingleStoreConnectionFields.tsx`: Connection controls for Host, Port, Database, Table Name, User, Password (via `VaultInput`), SSL mode dropdown (`disable`, `require`, `verify_ca`, `verify_identity`), and CA bundle path (`ssl_ca`).
  - `vectordb-singlestore.ts`: Validation helpers for required fields and plaintext TLS guards.
  - `index.ts`: Provider exports.
- [ ] 1.3 [frontend] In `VectorDB.tsx`, render `SingleStoreConnectionFields` when `provider === 'singlestore'`.
- [ ] 1.4 [frontend] Add localized UI strings in `VectorDB.messages.ts` and run `npm run extract:messages`.
- [ ] 1.5 [frontend] Add unit tests for SingleStore panel rendering and validation in `frontend/tests/unit/components/PropertiesPanel/CustomPanels/VectorDB/`.

## 2. Verification & OpenSpec Validation

- [ ] 2.1 [frontend] Run `openspec validate add-singlestore-vectordb-frontend --strict`.
- [ ] 2.2 [frontend] Run the frontend vitest suite for `frontend/tests/unit/components/PropertiesPanel/CustomPanels/VectorDB/`.
