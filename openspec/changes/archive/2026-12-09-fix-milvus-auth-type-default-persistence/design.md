# Design

## Decision: stamp the displayed value on every Milvus write

The panel already reads `auth_type` with a `standalone` fallback and stamps it on credential edits through `updateMilvusAuthField`. The same helper (renamed `updateMilvusConfigField`, since it is no longer credential-only) now handles Host, Port, Database and Secure. The feature mapping save handler adds `auth_type` to the patch it already merges with `mergeProviderConfig`.

An explicitly saved `auth_type` is the value displayed, so it is written back unchanged.

## Decision: no mount-time write

A `useEffect` that seeds the default on mount would mark the flow as modified whenever a Milvus node is opened. Persisting on the first real edit or save avoids that.

## Decision: backend keeps `auth_type` required

`auth_type` is the only field that selects the Milvus connection mode (`uri`, `token`, `lite`, `standalone`, `grpc`). A missing value must fail fast instead of silently becoming `standalone` against `localhost:19530`. Making the field optional would also change the published JSON schema and docs for every API consumer. The backend is therefore not changed.
