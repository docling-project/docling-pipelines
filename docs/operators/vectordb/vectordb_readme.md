# VectorDBOperator

Indexes document embeddings into a vector database for similarity search.

- **Short Name:** `vectordb`
- **Category:** VectorDB

---

## Overview

`VectorDBOperator` takes a PyArrow table containing document embeddings and indexes it into a
vector database. It uses a hexagonal architecture (ports and adapters) so that the core operator
logic is independent of the underlying database; switching providers only requires a config change.

Supported providers: OpenSearch, Milvus, Weaviate, SingleStore, Chroma.

---

## Key Features

- Multi-provider support via adapter pattern (OpenSearch, Milvus, Weaviate, SingleStore, Chroma)
- Automatic index/collection creation on first run, with schema validation on later runs
- Provider-specific resource name declared inside `provider_config`
- Configurable KNN engine and algorithm (NMSLIB, Faiss, Lucene for OpenSearch)
- Hybrid search support (dense + sparse embeddings)
- Weaviate: one named vector per embedding column, deterministic object UUIDs so re-ingesting a file updates its chunks in place, and BM25 keyword search over the content property (see [Sparse (BM25) mode](#sparse-bm25-mode-weaviate))
- SingleStore: one `VECTOR` column with a vector index per embedding column, upserts so re-ingesting a file updates its chunks in place, and an optional full-text index over the content column (see [SingleStore fields](#singlestore-provider_config-fields))
- Chroma: positional chunk IDs so re-ingesting a file updates its chunks in place, grouped stale-chunk lookup, and isolation of rejected chunks
- Batch-based indexing for throughput control
- Auto-detection of vector dimension from input data

---

## Operator Configuration

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "opensearch",
    "vector_dimension": 384,
    "provider_config": {
      "index_name": "my_documents",
      "host": "localhost",
      "port": 9200,
      "use_ssl": false,
      "verify_certs": false,
      "engine": "nmslib",
      "algorithm": "hnsw",
      "space_type": "l2"
    }
  },
  "depends_on": ["generate_embeddings"]
}
```

---

## Parameters

### Core parameters

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `provider` | string | Yes | — | Vector DB provider: `opensearch`, `milvus`, `weaviate`, `singlestore`, `chroma` |
| `add_sparse_vector` | boolean | No | `false` | Enable sparse (keyword) mode. For Weaviate this is BM25 over the content property; see [Sparse (BM25) mode](#sparse-bm25-mode-weaviate). This top-level flag is authoritative |
| `connection` | string | No | — | Non-secret label for the cluster the index lives on, for example `opensearch-prod`. Recorded on the document set data card; it does not select the host the node writes to. Must match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, so a URL, a `${VAR}` placeholder or a `vault://` reference is rejected by flow validation |
| `doc_id_column` | string | No | `"doc_id_hash"` | Column used as primary key |
| `embeddings_column` | string | No | `"embeddings"` | Column containing dense embeddings |
| `sparse_embeddings_column` | string | No | — | Column containing sparse embeddings for hybrid search |
| `vector_dimension` | integer | No | auto | Embedding dimension (auto-detected from data if omitted) |
| `provider_config` | object | **Yes** | — | Provider-specific settings including the resource name (see below) |

### OpenSearch `provider_config` fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `index_name` | string | **Yes** | — | Name of the OpenSearch index |
| `host` | string | No | `"localhost"` | OpenSearch host |
| `port` | integer | No | `9200` | OpenSearch port |
| `username` | string | No | — | Authentication username |
| `password` | string | No | — | Authentication password |
| `use_ssl` | boolean | No | `false` | Enable SSL/TLS |
| `verify_certs` | boolean | No | `false` | Verify SSL certificates |
| `engine` | string | No | `"nmslib"` | KNN engine: `nmslib`, `faiss`, `lucene` |
| `algorithm` | string | No | `"hnsw"` | Index algorithm. Which algorithms each `engine` supports is listed under `providers.opensearch.applicability` in the operator metadata (`faiss`: `hnsw`, `ivf`; `lucene`, `nmslib`, `jvector`: `hnsw`) |
| `space_type` | string | No | `"l2"` | Distance metric: `l2`, `cosinesimil`, `innerproduct` |
| `batch_size` | integer | No | `100` | Documents indexed per batch |
| `engine_parameters.ef_construction` | integer | No | `512` | Accuracy/speed tradeoff during indexing |
| `engine_parameters.m` | integer | No | `16` | Number of bi-directional links per node |
| `index_settings.number_of_shards` | integer | No | `1` | OpenSearch shards |
| `index_settings.number_of_replicas` | integer | No | `0` | OpenSearch replicas |
| `aws_auth` | boolean | No | `false` | Use AWS SigV4 auth (for AWS OpenSearch Service) |
| `aws_region` | string | No | — | AWS region (required when `aws_auth: true`) |

### Milvus `provider_config` fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `collection_name` | string | **Yes** | — | Name of the Milvus collection |
| `auth_type` | string | No | `"standalone"` | Auth mode: `lite` (Milvus Lite, embedded local — no Docker needed), `standalone`, `grpc`, `uri`, `token` |
| `uri` | string | Conditional | — | Local `.db` path for `lite`; pre-constructed URI for `uri` auth_type |
| `host` | string | Conditional | `"localhost"` | Milvus host (required for `standalone`, `grpc`, `token`) |
| `port` | integer | No | `19530` | Milvus port |
| `username` | string | No | — | Authentication username |
| `password` | string | No | — | Authentication password |
| `database` | string | No | `"default"` | Database name (not used for `lite`) |
| `secure` | boolean | No | `false` | Enable SSL/TLS (not used for `lite`) |
| `index_type` | string | No | `"HNSW"` (`"FLAT"` for `lite`) | Index type (only `FLAT` is supported for `lite`, and it is used when this is not set). Sparse index types are not accepted |
| `metric_type` | string | No | `"L2"` | Distance metric: `L2`, `IP`, `COSINE` |
| `batch_size` | integer | No | `100` | Documents indexed per batch |
| `add_sparse_vector` | boolean | No | `false` | Enable BM25 sparse vector hybrid search (not supported for `lite`) |

### Weaviate `provider_config` fields

The pinned `weaviate-client` 4.25.1 [requires Weaviate **1.32.0 or later**](https://github.com/weaviate/weaviate-python-client/blob/112476f7475fb803d211faa129a5c4a6a7808497/weaviate/connect/v4.py#L990-L1000).
The repository [real-server test fixture](#real-server-tests-weaviate) uses Weaviate 1.40.2. For setup options, see the
[Weaviate integration guide](../../integrations/weaviate/README.md).

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `collection_name` | string | **Yes** | — | Collection to write to. Must start with an upper-case ASCII letter and contain only ASCII letters, digits, and underscores |
| `connection_type` | string | No | `"custom"` | `custom` (explicit endpoints on a local or remote server) or `cloud` (managed Weaviate Cloud) |
| `host` | string | No | `"localhost"` | Server host (`custom`) |
| `port` | integer | No | `8080` | HTTP port (`custom`) |
| `secure` | boolean | No | `false` | Use TLS for HTTP (`custom`) |
| `grpc_host` | string | No | `host` | gRPC host |
| `grpc_port` | integer | No | `50051` | gRPC port |
| `grpc_secure` | boolean | No | `secure` | Use TLS for gRPC |
| `cluster_url` | string | Conditional | — | Weaviate Cloud cluster URL; required when `connection_type` is `cloud` |
| `auth_type` | string | No | `"none"` | `none`, `api_key`, `bearer_token`, or `client_password` |
| `api_key` | string | Conditional | — | Required for `api_key` |
| `bearer_token` | string | Conditional | — | Required for `bearer_token` |
| `username`, `password` | string | Conditional | — | Required for `client_password` |
| `timeout_init` | integer | No | `30` | Seconds allowed to connect |
| `timeout_query` | integer | No | `60` | Seconds allowed for a query |
| `timeout_insert` | integer | No | `120` | Seconds allowed for a batch insert |
| `skip_init_checks` | boolean | No | `false` | Skip optional SDK startup checks, not the minimum server version check, the adapter readiness check, or TLS verification |
| `trust_env` | boolean | No | `false` | Allow the SDK to read environment CA bundles and supported proxy settings for this connection |
| `batch_size` | integer | No | `100` | Chunks written per request (a batch is also split by payload size) |
| `index_type` | string | No | `"hnsw"` | `hnsw`, `flat`, or `dynamic`. `dynamic` requires a server started with `ASYNC_INDEXING=true` |
| `distance_metric` | string | No | `"cosine"` | `cosine`, `dot`, `l2-squared`, `manhattan`, or `hamming` |
| `index_parameters` | object | No | `{}` | Index-specific settings passed to the collection's vector index configuration |
| `add_sparse_vector` | boolean | No | `false` | Prefer the top-level `add_sparse_vector`; see [Sparse (BM25) mode](#sparse-bm25-mode-weaviate) |

Notes:

- **Connection type.** Choose **Custom endpoint** (`custom` in flow JSON) for a local or remote Weaviate server with a host and HTTP/gRPC ports. Choose **Weaviate Cloud** (`cloud`) for a cluster URL from the Weaviate Cloud console.
- **TLS with credentials.** For `custom` connections, any `auth_type` other than `none` requires both `secure` and `grpc_secure` (which defaults to `secure`) to be `true`, so credentials are never sent unencrypted.
- **Authentication in the UI.** The editor offers None, API key, and Bearer token. A valid `client_password` configuration supplied through the flow JSON or API remains usable and is not rewritten. If those credentials are missing or invalid, the selector explains how to fix the flow or switch authentication methods.
- **Credential references.** Credential fields accept a literal value, a `$VAR` or `${VAR}` environment reference, or a `vault://` reference; see [Credentials from Vault](#credentials-from-vault). A string that is all upper case and contains an underscore (for example `MY_TOKEN`) is replaced by the environment variable of the same name when one exists, so use an explicit `$VAR` reference for environment-sourced secrets.
- **Identity property.** The primary feature must be mapped to `pk`. It is stored as a field-tokenized text property and is distinct from the Weaviate object UUID, which the adapter derives deterministically from the chunk key.
- **Unsupported options.** `schema_template_path` is OpenSearch-only and is ignored with a warning. Docling
  Pipelines does not enforce per-document ACLs for Weaviate: a mapped `allowed_users` is dropped with a warning,
  and the ACL-filtered retrieval API is OpenSearch-only.

#### Custom CA certificates (Weaviate)

For UI and CLI setup, see
[Connect to a custom Weaviate endpoint with TLS and an API key](../../integrations/weaviate/TLS_API_KEY.md).

Set `provider_config.trust_env` to `true` to let the pinned SDK's HTTP clients, including its OpenID Connect
(OIDC) sessions, use `SSL_CERT_FILE` (or `SSL_CERT_DIR`) and supported proxy settings from the environment. The
option applies to both connection types, collection enrichment, and runtime writes. In the UI, set it in Advanced
JSON. The default is `false`; `null` is invalid in both enrichment and runtime.
The pinned SDK [passes the setting to OIDC authentication](https://github.com/weaviate/weaviate-python-client/blob/112476f7475fb803d211faa129a5c4a6a7808497/weaviate/connect/v4.py#L504-L511)
and [uses it for OIDC HTTP requests](https://github.com/weaviate/weaviate-python-client/blob/112476f7475fb803d211faa129a5c4a6a7808497/weaviate/connect/authentication.py#L138-L224).

gRPC uses `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` independently of `trust_env`. Setting a CA bundle for one transport does
not configure trust for the other. Neither `trust_env` nor `skip_init_checks` disables certificate or hostname
verification. No change to the installed `certifi` bundle is needed.

#### Sparse (BM25) mode (Weaviate)

The adapter does not store a separate sparse vector. Weaviate ranks keyword matches over the inverted index of the
mapped content property at query time using BM25 (`k1=1.2`, `b=0.75` by default). Hybrid queries combine BM25 and
vector search. Setting `add_sparse_vector: true` configures the operator's sparse mode; it does not enable the search
API. Keyword queries already work on the searchable, `word`-tokenized content property even when the flag is off.

- Set `add_sparse_vector: true` at the top level of the node `config`. Setting it only inside `provider_config` records the BM25 parameters but does not enable sparse-only runs.
- The content feature must be mapped (for example `content` to `text`). A `sparse_embeddings` mapping is accepted and ignored.
- A sparse-only run (no dense embedding column) creates a keyword-only collection: one non-indexed named vector (named `keyword_only`) and objects written without a vector. Hybrid runs (dense plus BM25) are unaffected.

> **WARNING:** Sparse-only runs currently require in-memory chunks from upstream operators. The standard extract, chunker, vectordb pipeline produces memory-mapped chunks and does not qualify: with no embeddings column, every affected document is recorded as failed. Add an embeddings operator (hybrid mode) or keep chunks in memory upstream.

- An existing collection must have a searchable, `word`-tokenized property in whichever column the content feature is mapped to (for example `text` or `body`); this cannot be changed after the collection is created.
- If the selected mapping is incompatible but the collection has a usable target, the mapping editor stays open. Correct the target column and save; the editor rechecks the mapping before saving it.

**Verify hybrid search.** Copy the [Weaviate sample flow](../../../sample_flows/vectordb/weaviate_integration.json)
into a new file and use a dedicated collection. Set `add_sparse_vector: true` in the VectorDB node's `config` and
keep the Embeddings operator and the `content` → `text` and `embeddings` → `vector_embeddings` mappings. Index a
small document containing a distinctive word, such as `quartz`, and confirm there are no indexing failures.

Use a connected Weaviate Python client to run the queries below. Replace `DocpipeChunks` with your collection name.
For this check, reuse the matching object's stored vector to verify the named-vector search path without another
embedding request. For real queries, embed the query text with the model used to index the collection.

```python
collection = client.collections.get("DocpipeChunks")
keyword_results = collection.query.bm25(
    query="quartz", query_properties=["text"], include_vector=["vector_embeddings"], limit=5
)
match = next(
    (obj for obj in keyword_results.objects if "quartz" in str(obj.properties.get("text") or "").lower()),
    None,
)
assert match is not None, "No BM25 match for 'quartz'; check the indexed document and its text mapping."

hybrid_results = collection.query.hybrid(
    query="quartz",
    query_properties=["text"],
    vector=match.vector["vector_embeddings"],
    target_vector="vector_embeddings",
    limit=5,
)
assert any(obj.uuid == match.uuid for obj in hybrid_results.objects)
```

This verifies keyword and hybrid retrieval in Weaviate, not document-level access control. The VectorDB operator
indexes data; it does not serve search queries.

### SingleStore `provider_config` fields

The operator writes to an existing database and creates the table on the first run. Each row of the table is one
chunk. `pk`, `document_id`, and `document_name` are always created; `document_id` is the document's `id`, falling
back to the document hash. Each dense vector column becomes a `VECTOR(n, F32)` column with a vector index.
Re-ingesting a file upserts its chunks and deletes the chunks that are no longer present. For setup, see the
[local Docker walkthrough](../../../USER_GUIDE_PIPELINE_SETUP.md#alternative-singlestore-server-with-docker).

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `database` | string | **Yes** | — | Name of an existing database. A plain identifier of at most 64 characters |
| `table_name` | string | **Yes** | — | Table to write to; created when it does not exist. A plain identifier of at most 64 characters |
| `host` | string | No | `"localhost"` | Server host name or IP address (not a URL) |
| `port` | integer | No | `3306` | Server port |
| `user` | string | No | `"root"` | Database user |
| `password` | string | No | — | Literal, `$VAR` / `${VAR}` reference, or `vault://` reference. Rejected with `ssl_mode: "disable"` |
| `ssl_mode` | string | No | `"require"` | `disable`, `require` (encrypts without verifying the certificate), `verify_ca`, or `verify_identity` |
| `ssl_ca` | string | No | — | CA bundle path used by `verify_ca` and `verify_identity`; the system trust store is used when omitted |
| `index_type` | string | No | `"hnsw_flat"` | Vector index type for new tables: `hnsw_flat`, `ivf_flat`, `flat` |
| `distance_metric` | string | No | `"dot_product"` | `dot_product` or `euclidean_distance`. It must match the metric used at query time for SingleStore to use the index |
| `batch_size` | integer | No | `100` | Rows inserted per batch |
| `timeout_connect` | integer | No | `10` | Connection timeout in seconds |
| `timeout_query` | integer | No | `60` | Query timeout in seconds |

- **Full-text mode.** With top-level `add_sparse_vector: true`, a full-text index is created on the column mapped from `content`, and that mapping is required. No sparse vector is stored, and a `sparse_embeddings` mapping is accepted but ignored.
- **Existing tables.** The vector dimension and the distance metric of the existing vector index must match the run. Missing columns are reported as errors and are not added.
- **Access control.** Document ACLs are not stored or enforced; a mapped `allowed_users` is dropped with a warning.

### Chroma `provider_config` fields

Install the client with `pip install "docling-pipelines[chroma]"`. It installs `chromadb-client` 1.5.9, the HTTP-only package.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `collection_name` | string | **Yes** | — | Collection to write to: 3 to 512 characters from `[a-zA-Z0-9._-]`, starting and ending with a letter or digit, without `..`. At most 128 on Chroma Cloud |
| `connection_type` | string | No | `"server"` | `server` (local or remote Chroma server) or `cloud` (Chroma Cloud) |
| `host` | string | No | `"localhost"` | Server host name or IP address, without a scheme, port or path (`server`) |
| `port` | integer | No | `8000` | Server port (`server`) |
| `secure` | boolean | No | `false` | Use HTTPS (`server`). Chroma Cloud always uses HTTPS |
| `tenant` | string | No | — | Tenant, from `[a-zA-Z0-9._-]`. Defaults to `default_tenant`, or is inferred from the key (`cloud`) |
| `database` | string | No | — | Database, from `[a-zA-Z0-9._-]`. Defaults to `default_database`, or is inferred from the key (`cloud`) |
| `auth_type` | string | No | `"none"` | `none` or `token` (`server`). With `none`, `api_key` and `auth_header` are ignored with a warning |
| `auth_header` | string | No | `"authorization"` | Header for the token: `authorization` (sent as a bearer token) or `x-chroma-token` |
| `api_key` | string | Conditional | — | Chroma Cloud API key, or the token when `auth_type` is `token` |
| `distance_metric` | string | No | `"cosine"` | `cosine`, `l2`, or `ip`. Fixed when the collection is created |
| `index_parameters` | object | No | `{}` | HNSW settings for a new collection: `ef_construction`, `max_neighbors`, `ef_search`, `batch_size`, `sync_threshold`. Ignored by Chroma Cloud |
| `batch_size` | integer | No | `500` | Maximum chunks per write, 1 to 1000. The server limit applies when it is lower, and at most 300 on Chroma Cloud |
| `timeout` | integer | No | `60` | Seconds allowed to connect and for each attempt of a request, 1 to 300. See [Tuning](#tuning-chroma) for the longest wait |

Notes:

- **Stored record.** The record ID is the chunk key, the chunk text is stored as the Chroma document even when `content` is not mapped, and the other mapped features become metadata. Lists of mixed types and nested values are stored as JSON text, and `NaN` becomes null.
- **Excluded text.** When `content` has `available_for_vector_db: false`, no text is stored, and a re-ingest clears text that an earlier run stored.
- **Changed mappings.** A re-ingest clears a mapped value that is now missing. A column that is no longer mapped keeps its old values; write to a new collection to drop them.
- **`docpipe_file_key`.** Every record carries this metadata key. It identifies the source document, so that a re-ingest can remove surplus chunks. Records without it, written by other tools, are never removed.
- **TLS with credentials.** A token needs `secure: true`, except when `host` is `localhost` or another loopback address. A Chroma server does not terminate TLS or check tokens itself, so put a reverse proxy that does both in front of it.
- **Collections from other tools.** A collection that stores an embedding function is rejected, because Docling Pipelines supplies every vector. Create the collection without one, or let the operator create it.
- **Environment.** The Chroma client's `CHROMA_*` variables and `.env` file are not read; only `provider_config` decides the connection. Proxy variables such as `HTTPS_PROXY` and `NO_PROXY` still apply.
- **Chroma Cloud.** The adapter follows Chroma's documented limits, but it has not been tested against a Chroma Cloud account. A flow that may exceed a default quota, such as 32 metadata keys per record or 36 bytes per key, gets a validation warning.
- **Unsupported options.** Sparse mode, binary vectors, and more than one dense vector column are rejected. A mapped `allowed_users` and `schema_template_path` are ignored with a warning.

#### Tuning (Chroma)

- **Concurrency.** Each micro-batch has one writer, so `max_concurrent_batches` in `global_config` sets the number of parallel writers.
- **Connection limit.** All flows in one process share a client per server and credential, with at most `DOCPIPE_CHROMA_MAX_CONNECTIONS` requests in progress (environment variable, 1 to 100, default 10, read when a client is opened; restart the process to change it). The default equals Chroma Cloud's default limit of concurrent writes per collection.
- **Distributed runs.** Each worker process has its own limit. Divide the total that the server can take by the number of processes.
- **Batch size.** Many small writes at the same time can slow a Chroma server down. In a local test with 50,000 chunks of 768 dimensions and 4 writers, batches of 500 were written about 4 times faster than batches of 200. Chroma itself suggests 50 to 250 records per write, so try a lower value if requests time out.
- **Longest wait.** A request that times out is tried 3 times with short pauses, so a server that stops answering holds a micro-batch for about three times `timeout`: about 3 minutes by default, and 15 minutes at the maximum of 300. The write then stops. Between attempts the micro-batch keeps its worker thread, but other flows can use its connection slot. Lower `timeout` to fail sooner.
- **Bulk loads.** A higher `sync_threshold` in `index_parameters` makes the server save the index less often.
- **Memory.** A Chroma server keeps its index in memory: plan about 4 GB for each million 1,024-dimension vectors.

---

## Output Columns

The operator does not add or remove columns. The input table is returned unchanged to allow
chaining with downstream operators.

**Required input columns:**

| Column | Type | Required | Tags | Description |
|---|---|---|---|---|
| `doc_id_hash` (or `doc_id_column`) | String | Yes | `mandatory`, `primary` | Unique document ID — used as the primary key |
| `embeddings` (or `embeddings_column`) | Vector (Dense) | Yes | `mandatory` | Dense vector embeddings for similarity search |
| `sparse_embeddings` (or `sparse_embeddings_column`) | Vector (Sparse) | No | — | Sparse vector embeddings for hybrid search |
| `content` | String | No | — | Text content of the document; stored for filtering and retrieval |

---

## Examples

### Example 1 — Basic OpenSearch (local, no auth)

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "opensearch",
    "vector_dimension": 384,
    "provider_config": {
      "index_name": "documents",
      "host": "localhost",
      "port": 9200,
      "use_ssl": false,
      "verify_certs": false
    }
  },
  "depends_on": ["embeddings"]
}
```

### Example 2 — OpenSearch with Faiss and custom settings

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "opensearch",
    "vector_dimension": 1536,
    "provider_config": {
      "index_name": "research_papers",
      "host": "opensearch.example.com",
      "port": 9200,
      "username": "admin",
      "password": "${OPENSEARCH_PASSWORD}",
      "batch_size": 500,
      "engine": "faiss",
      "algorithm": "hnsw",
      "space_type": "l2",
      "engine_parameters": {
        "ef_construction": 512,
        "m": 16
      }
    }
  },
  "depends_on": ["embeddings"]
}
```

### Example 3 — AWS OpenSearch Service

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "opensearch",
    "vector_dimension": 1536,
    "provider_config": {
      "index_name": "documents",
      "host": "search-domain.us-east-1.es.amazonaws.com",
      "port": 443,
      "use_ssl": true,
      "verify_certs": true,
      "aws_auth": true,
      "aws_region": "us-east-1",
      "engine": "faiss",
      "algorithm": "hnsw"
    }
  },
  "depends_on": ["embeddings"]
}
```

### Example 4 — Hybrid search (dense + sparse) with OpenSearch

```json
{
  "type": "vectordb",
  "name": "index_hybrid",
  "config": {
    "provider": "opensearch",
    "embeddings_column": "dense_embeddings",
    "sparse_embeddings_column": "sparse_embeddings",
    "vector_dimension": 768,
    "provider_config": {
      "index_name": "hybrid_search",
      "host": "localhost",
      "port": 9200,
      "engine": "nmslib",
      "algorithm": "hnsw"
    }
  },
  "depends_on": ["embeddings"]
}
```

### Example 5 — Milvus Lite (container-free local)

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "milvus",
    "provider_config": {
      "collection_name": "local_docs",
      "auth_type": "lite",
      "uri": "./data/milvus/local_docs.db",
      "index_type": "FLAT",
      "metric_type": "COSINE",
      "batch_size": 100
    }
  },
  "depends_on": ["embeddings"]
}
```

> Set `enable_micro_batching: false` in `global_config` — Milvus Lite holds a single-process file lock. See [`sample_flows/quickstart/milvus_lite_integration.json`](../../../sample_flows/quickstart/milvus_lite_integration.json) for a complete working flow.

### Example 6 — Milvus (standalone)

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "milvus",
    "provider_config": {
      "collection_name": "my_collection",
      "auth_type": "standalone",
      "host": "localhost",
      "port": 19530,
      "username": "<USERNAME>",
      "password": "<PASSWORD>",
      "database": "default",
      "secure": false,
      "index_type": "HNSW",
      "metric_type": "L2"
    }
  },
  "depends_on": ["embeddings"]
}
```

### Example 7 — Weaviate (self-hosted)

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "weaviate",
    "provider_config": {
      "collection_name": "DocpipeChunks",
      "host": "localhost",
      "port": 8080,
      "grpc_port": 50051,
      "distance_metric": "cosine"
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "content", "mapped_column_name": "text" },
      { "feature_name": "name", "mapped_column_name": "doc_name" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" }
    ]
  },
  "depends_on": ["embeddings"]
}
```

### Example 8 — Weaviate Cloud with an API key

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "weaviate",
    "provider_config": {
      "collection_name": "DocpipeChunks",
      "connection_type": "cloud",
      "cluster_url": "https://my-cluster.weaviate.cloud",
      "auth_type": "api_key",
      "api_key": "$WEAVIATE_API_KEY"
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "content", "mapped_column_name": "text" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" }
    ]
  },
  "depends_on": ["embeddings"]
}
```

### Example 9 — Weaviate with two embedding models

Each dense column becomes its own named vector.

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "weaviate",
    "provider_config": {
      "collection_name": "DualEmbeddings",
      "host": "localhost"
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "content", "mapped_column_name": "text" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" },
      { "feature_name": "embeddings_alt", "mapped_column_name": "vector_embeddings_alt" }
    ]
  },
  "depends_on": ["merge_embeddings"]
}
```

### Example 10 — Weaviate hybrid (dense plus BM25)

```json
{
  "type": "vectordb",
  "name": "index_hybrid",
  "config": {
    "provider": "weaviate",
    "add_sparse_vector": true,
    "provider_config": {
      "collection_name": "HybridChunks",
      "host": "localhost"
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "content", "mapped_column_name": "text" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" }
    ]
  },
  "depends_on": ["embeddings"]
}
```

For a sparse-only run, omit the embeddings feature and see the in-memory chunk requirement under [Sparse (BM25) mode](#sparse-bm25-mode-weaviate).

### Example 11 — SingleStore

```json
{
  "type": "vectordb",
  "name": "index_singlestore",
  "config": {
    "provider": "singlestore",
    "provider_config": {
      "host": "localhost",
      "database": "docpipe",
      "table_name": "docpipe_chunks",
      "password": "${SINGLESTORE_PASSWORD}",
      "ssl_mode": "require"
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "content", "mapped_column_name": "text" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" }
    ]
  },
  "depends_on": ["embeddings"]
}
```

### Example 12 — Chroma server

```json
{
  "type": "vectordb",
  "name": "index_documents",
  "config": {
    "provider": "chroma",
    "provider_config": {
      "collection_name": "docpipe-chunks",
      "host": "localhost",
      "port": 8000
    },
    "feature_mappings": [
      { "feature_name": "doc_id_hash", "mapped_column_name": "pk" },
      { "feature_name": "name", "mapped_column_name": "document_name" },
      { "feature_name": "embeddings", "mapped_column_name": "vector_embeddings" }
    ]
  },
  "depends_on": ["embeddings"]
}
```

To use Chroma Cloud, replace `host` and `port` with `"connection_type": "cloud"` and `"api_key": "$CHROMA_API_KEY"`.
See [`chroma_integration.json`](../../../sample_flows/vectordb/chroma_integration.json) for a complete flow.

---

## Credentials from Vault

Connection fields under `provider_config` accept a `vault://` reference as the whole value:

- OpenSearch: `host`, `username`, `password`, `jwt_token`, `aws_region`
- Milvus: `host`, `uri`, `database`, `username`, `password`, `token`
- Weaviate: `api_key`, `bearer_token`, `username`, `password`
- SingleStore: `password`
- Chroma: `api_key`, `host`

```json
{
  "provider": "opensearch",
  "provider_config": {
    "host": "vault://hashicorp/opensearch/prod#host",
    "username": "vault://hashicorp/opensearch/prod#username",
    "password": "vault://hashicorp/opensearch/prod#password"  # pragma: allowlist secret
  }
}
```

Naming fields such as `index_name` and `collection_name` never accept a reference. The platform resolves a reference
only if its path matches `secrets.vault.allowed_paths`, and a literal `host` or `uri` next to a reference must match
`secrets.vault.allowed_destinations`. See the [Secrets Guide](../../guides/SECRETS_GUIDE.md#declared-secret-fields) and
the [sample flow](../../../sample_flows/vectordb/opensearch_vault_integration.json).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `DocpipeException: index_name is required` | `index_name` missing from OpenSearch `provider_config` | Add `"index_name": "<your-index>"` inside `provider_config` |
| `DocpipeException: collection_name is required` | `collection_name` missing from Milvus `provider_config` | Add `"collection_name": "<your-collection>"` inside `provider_config` |
| `ConnectionError` to OpenSearch | Service not running or wrong host/port | Start OpenSearch; verify `host` and `port` in `provider_config` |
| `Index already exists` on re-run | Index was already created by a previous run | This is safe — the operator skips creation if the index exists and validates its schema |
| `KeyError: doc_id_hash` | Input table missing the ID column | Ensure `DocIdHashOperator` runs before `VectorDBOperator` |
| `KeyError: embeddings` | Input table missing the embeddings column | Ensure `EmbeddingsOperator` runs before `VectorDBOperator` |
| Vector dimension mismatch | `vector_dimension` does not match embedding model output | Omit it for auto-detection, or set it to match your model (e.g. 384, 768, 1536) |
| Slow indexing | `batch_size` too small | Increase `batch_size` to 500–1000 inside `provider_config` |
| Weaviate: credentials rejected over a plaintext connection | `auth_type` is not `none` but `secure` or `grpc_secure` is `false` | Set `secure: true` (and `grpc_secure: true` if you override it) |
| Weaviate: flow validation reports configuration errors | A configuration problem (bad `collection_name`, missing credential, unset `$VAR`, reserved property name, bad `pk` mapping) found by `validate()` before any connection | Read the listed messages; they name the field without echoing secret values |
| Weaviate: primary feature rejected | The primary feature is mapped to a name other than `pk`, or another feature is mapped to `pk` | Map `doc_id_hash` (or your `doc_id_column`) to `pk` |
| Weaviate: documents with a null `id` | Rows without an `id` | Chunks are keyed by the document hash instead; no action needed |
| Weaviate: cannot connect | gRPC port unreachable (the client needs both HTTP and gRPC) | Publish port 50051 and set `grpc_host` and `grpc_port` |
| Weaviate: collection name rejected | Name does not start with an upper-case ASCII letter | Use a name such as `DocpipeChunks`; Weaviate capitalizes the first letter |
| Weaviate: property name rejected | Name is reserved (for example `id`, `_additional`) or begins with an upper-case letter (the server lower-cases it) | Map the feature to a lower-case, non-reserved name |
| Weaviate: dimension mismatch | The existing collection's named vector has a different dimension than the embeddings | Use the matching model, or write to a new collection |
| Weaviate: existing collection rejected | Its `pk` property is `word`-tokenized, or the property the content feature is mapped to is not searchable or not `word`-tokenized | These cannot be changed in place; create a new collection |
| Weaviate: `dynamic` index refused | The server was not started with `ASYNC_INDEXING=true` | Enable async indexing on the server or use `hnsw` or `flat` |
| Weaviate: unexpected quantization | The server applies `DEFAULT_QUANTIZATION` to new collections | Check the server's environment; this is not set by the operator |
| Weaviate: sparse mode fails | The content feature is unmapped or the existing content property is not searchable | Map `content` and use a collection whose content property is searchable |
| Weaviate: `allowed_users` ignored | The adapter does not support Docling Pipelines document ACLs | Use OpenSearch when ACL-enforced reads are required |
| Weaviate: `schema_template_path` ignored | The option is OpenSearch-only | Remove it for Weaviate |
| SingleStore: password rejected with `ssl_mode: "disable"` | Credentials must not be sent over an unencrypted connection | Use `require`, `verify_ca`, or `verify_identity` |
| SingleStore: cannot connect or unknown database | The server is unreachable, or the database does not exist (the operator never creates it) | Check `host` and `port`, and create the database before the run |
| SingleStore: dimension mismatch | The existing table's `VECTOR` column has a different dimension than the embeddings | Use the matching model, or write to a new table |
| SingleStore: distance metric mismatch | The existing vector index was created with a different `distance_metric` | Set `distance_metric` to the index's metric, or write to a new table |
| SingleStore: existing table rejected | The table lacks a column the mappings need (columns are not added to an existing table) | Add the column in SingleStore, or write to a new table |
| SingleStore: invalid database or table name | Name is not a plain identifier (letters, digits, underscores; not starting with a digit) | Use a name such as `docpipe_chunks` |
| SingleStore: `allowed_users` ignored | The adapter does not support Docling Pipelines document ACLs | Use OpenSearch when ACL-enforced reads are required |
| SingleStore: `schema_template_path` ignored | The option is OpenSearch-only | Remove it for SingleStore |
| Chroma: `Failed to import adapter 'chroma'` | The Chroma client is not installed | Run `pip install "docling-pipelines[chroma]"` |
| Chroma: `Failed to connect to Chroma at ...` | Nothing listens there, the server does not answer within `timeout`, or HTTP and HTTPS are mixed up | Check `host`, `port` and `secure`; raise `timeout` for a slow server |
| Chroma: collection rejected because of an embedding function | Another tool created the collection with one | Write to a collection that has none |
| Chroma: distance metric or dimension mismatch | The collection was created with another metric or embedding model | Match the collection, or write to a new one. The metric cannot be changed in place |
| Chroma: `did not report the distance metric` | The server returned no metric for the existing collection, so a mismatch cannot be ruled out | Write to a new collection |
| Chroma: several vector columns rejected | A Chroma record holds one vector | Write each embedding model to its own collection |
| Chroma Cloud: some chunks rejected | A chunk exceeds a quota, such as 16,384 bytes of text | Reduce the chunk size, or ask Chroma to raise the quota |

---

## Architecture

### Hexagonal design

```text
VectorDBOperator (application layer)
    └── VectorStorePort (interface)
            ├── OpenSearchAdapter (outbound adapter)
            │       ├── OpenSearchClient         (connection)
            │       ├── OpenSearchIndexManager   (index ops)
            │       └── OpenSearchBatchProcessor (bulk indexing)
            ├── MilvusAdapter (outbound adapter)
            │       ├── MilvusClient             (connection)
            │       ├── MilvusIndexManager       (collection ops)
            │       └── MilvusBatchProcessor     (bulk insertion)
            ├── WeaviateAdapter (outbound adapter)
            │       ├── WeaviateClient           (connection)
            │       ├── WeaviateIndexManager     (collection ops)
            │       └── WeaviateBatchProcessor   (bulk insertion)
            ├── SingleStoreAdapter (outbound adapter)
            │       ├── SingleStoreClient           (connection)
            │       ├── SingleStoreIndexManager     (table ops)
            │       └── SingleStoreBatchProcessor   (bulk upserts)
            └── ChromaAdapter (outbound adapter)
                    ├── ChromaClientPool         (shared connection)
                    ├── ChromaIndexManager       (collection ops)
                    └── ChromaBatchProcessor     (bulk upsert)
```

Adding a new provider requires only a new adapter class decorated with `@register_vector_store("provider_name")`.

### Engine selection guide (OpenSearch)

| Engine | Best for |
|---|---|
| `nmslib` | General use, balanced accuracy/speed |
| `faiss` | Large-scale datasets (millions of docs) |
| `lucene` | Smaller datasets, no native dependency |

### Typical pipeline position

```text
Ingest → Extract → Chunker → Embeddings → VectorDBOperator
```

### Real-server tests (Weaviate)

The Weaviate suite runs against a real server and is manual-only: it is not part of the default test run and is intended as a pre-release check. The server must have `AUTOSCHEMA_ENABLED=false`; the suite fails if the server accepts an undeclared property.

```bash
docker compose -f deployments/docker/services/docker-compose.weaviate.yml up -d
pytest -m integration tests/integration/weaviate
```

The `dynamic` index scenario needs a second server with async indexing, started with `docker compose -f deployments/docker/services/docker-compose.weaviate.yml --profile async up -d weaviate-async`. To use an existing server instead, set `DOCPIPE_TEST_WEAVIATE_HOST` (with optional `DOCPIPE_TEST_WEAVIATE_PORT` and `DOCPIPE_TEST_WEAVIATE_GRPC_PORT`). The compose file is for tests only; do not use it to deploy Weaviate.

### Real-server tests (SingleStore)

The SingleStore suite runs against a real server and is manual-only: it is not part of the default test run. The suite creates and drops its own database. It skips with a "BLOCKED" reason when no server is reachable, and a skip is not a pass.

```bash
export SINGLESTORE_LICENSE=<license key>
export SINGLESTORE_ROOT_PASSWORD=<test password>
docker compose -f deployments/docker/docker-compose.singlestore.yml up -d
DOCPIPE_TEST_SINGLESTORE_PASSWORD="$SINGLESTORE_ROOT_PASSWORD" pytest -m integration tests/integration/singlestore
```

To use an existing server instead, set `DOCPIPE_TEST_SINGLESTORE_HOST` (with optional `DOCPIPE_TEST_SINGLESTORE_PORT`, `DOCPIPE_TEST_SINGLESTORE_USER`, `DOCPIPE_TEST_SINGLESTORE_PASSWORD`, and `DOCPIPE_TEST_SINGLESTORE_SSL_MODE`). The compose file is for tests only; do not use it to deploy SingleStore. On Apple Silicon (macOS ARM64), Docker Desktop runs the container using `linux/amd64` emulation.

### Sample flows

- [`sample_flows/vectordb/opensearch_integration.json`](../../../sample_flows/vectordb/opensearch_integration.json)
- [`sample_flows/vectordb/milvus_integration.json`](../../../sample_flows/vectordb/milvus_integration.json)
- [`sample_flows/vectordb/weaviate_integration.json`](../../../sample_flows/vectordb/weaviate_integration.json)
- [`sample_flows/vectordb/singlestore_integration.json`](../../../sample_flows/vectordb/singlestore_integration.json)
- [`sample_flows/operators/entity_extraction_litellm.json`](../../../sample_flows/operators/entity_extraction_litellm.json)
