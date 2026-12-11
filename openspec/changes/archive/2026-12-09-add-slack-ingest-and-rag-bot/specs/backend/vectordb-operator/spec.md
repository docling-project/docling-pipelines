## ADDED Requirements

### Requirement: Milvus database environment variable resolution
`MilvusAdapter` SHALL resolve `${VAR}` environment variable references for `database` configuration using `resolve_env_var`, consistent with `host`, `uri`, `token`, `username`, and `password`.

#### Scenario: Standalone Milvus database resolves from environment variable
- **WHEN** `MilvusAdapter` is initialized with `auth_type: "standalone"` and `database: "${MILVUS_DATABASE}"` while `MILVUS_DATABASE` is set in the environment
- **THEN** `MilvusClient` receives the resolved database name instead of the literal `"${MILVUS_DATABASE}"` string

### Requirement: Milvus Lite OpenMP and gRPC lifecycle hardening
`MilvusClient` SHALL initialize PyTorch's OpenMP runtime before loading Milvus Lite (`faiss`) and SHALL configure `MILVUS_LITE_GRPC_OPTIONS` (`grpc.keepalive_permit_without_calls: False`) to prevent macOS OpenMP segfaults and idle gRPC `GOAWAY` disconnects.

#### Scenario: Milvus Lite connection initializes OpenMP and disables idle keepalive pings
- **WHEN** `MilvusClient` connects with `auth_type: "lite"`
- **THEN** `init_torch_openmp_before_milvus_lite()` executes before constructing `PyMilvusClient` with `MILVUS_LITE_GRPC_OPTIONS`

### Requirement: Load existing Milvus collection before stale-chunk lookup
`MilvusIndexManager` SHALL load an existing collection into memory via `load_collection()` after validating its schema so subsequent stale-chunk queries succeed even when the collection was released in a prior process.

#### Scenario: Existing collection is loaded before indexing
- **WHEN** `MilvusIndexManager` validates an existing Milvus collection
- **THEN** it calls `load_collection(collection_name=...)` before returning so stale primary key queries execute cleanly
