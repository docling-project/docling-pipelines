# Tasks

## 1. Frontend

- [x] 1.1 Write `auth_type` with Milvus Host, Port, Database and Secure edits
- [x] 1.2 Write `auth_type` with the Milvus feature mapping save
- [x] 1.3 Verify no controller write on mount and no change to OpenSearch behaviour

## 2. Backend

- [x] 2.1 Default `auth_type` to `standalone` in `MilvusConfig`, `MilvusAdapter` and `MilvusResourceMetadata`
- [x] 2.2 Verify explicit, empty and invalid values are not defaulted and are still rejected by `MilvusClient`

## 3. Documentation

- [x] 3.1 Mark `auth_type` optional with default `standalone` in the Milvus docs

## 4. Validation

- [x] 4.1 Run VectorDB frontend and backend unit tests, lint and typecheck
- [ ] 4.2 Run `openspec validate fix-milvus-auth-type-default-persistence --strict` (CLI not installed locally; run in CI or after installing the CLI)

## Workflow follow-up

- Archive the change after review with `openspec archive fix-milvus-auth-type-default-persistence`.
