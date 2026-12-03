# Design

## Decision: stamp the displayed value on every Milvus write

The panel already reads `auth_type` with a `standalone` fallback and stamps it on credential edits through `updateMilvusAuthField`. The same helper (renamed `updateMilvusConfigField`, since it is no longer credential-only) now handles Host, Port, Database and Secure. The feature mapping save handler adds `auth_type` to the patch it already merges with `mergeProviderConfig`.

An explicitly saved `auth_type` is the value displayed, so it is written back unchanged.

## Decision: no mount-time write

A `useEffect` that seeds the default on mount would mark the flow as modified whenever a Milvus node is opened. Persisting on the first real edit or save avoids that.

## Decision: backend default applied where `auth_type` is read

`MilvusConfig.auth_type` defaults to `standalone` (aligning the generated metadata with the documentation). `MilvusAdapter` and `MilvusResourceMetadata` read `provider_config` directly rather than through `MilvusConfig`, so they apply the same default with `OperatorConstants.VectorDB.AUTH_TYPE_STANDALONE`. `MilvusClient` keeps requiring a non-empty, valid value, so an explicit empty or invalid `auth_type` is still rejected.

Compatibility: flows and API consumers that already send `auth_type` see no change. Consumers reading provider metadata now see `default: "standalone"` for `auth_type`.
