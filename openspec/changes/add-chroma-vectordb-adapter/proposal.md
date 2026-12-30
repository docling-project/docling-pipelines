# Proposal

## Why

The `vectordb` operator supports OpenSearch, Milvus and Weaviate. Issue [#928](https://github.com/docling-project/docling-pipelines/issues/928) asks for [Chroma](https://github.com/chroma-core/chroma), a widely used open-source vector database. Chroma fits the existing `VectorStorePort`, so it can be added as an outbound adapter without changing the port or the operator's write path.

## Delivery

Issue #928 is covered by two changes, delivered together as one stack of four pull requests. Each pull request targets the one before it.

| Pull request | Change | Contents | Effect on users |
|---|---|---|---|
| 1. Specs | Both | Both OpenSpec changes, no code | None |
| 2. Storage engine | `add-chroma-vectordb-adapter` (this change) | Configuration, client, connection pool, collection, batches, `chroma` extra | None. `chroma` is still an unknown provider |
| 3. Provider | `add-chroma-vectordb-adapter` (this change) | Adapter, registration, enrichment, lineage, docs, sample flow | Server and Cloud are available |
| 4. Persistent mode | `add-chroma-persistent-mode` | Embedded mode and the `chroma-persistent` extra | Persistent mode is available |

The changes are separate because persistent mode needs a package with open security advisories. This change is complete without it.

## What Changes

All changes are **backend-only**: the `vectordb` operator and its storage adapters. No REST route changes.

- **New adapter** in `src/docpipe/core/operators/vectordb/adapters/outbound/chroma/`, for Chroma servers and Chroma Cloud.
- **Shared connection pool**: micro-batches and flows in one process share clients and one limit on concurrent requests, set by `DOCPIPE_CHROMA_MAX_CONNECTIONS`.
- **Operator wiring**: lazy registration, provider schema, secret fields and descriptions in `vectordb_operator.py`; enrichment routing in `metadata_fetcher.py`; constants in `operator_constants.py`.
- **Lineage**: a naming rule for Chroma datasets in `dataset_naming.py`.
- **Packaging**: a `chroma` extra with `chromadb-client==1.5.9` in the root and `slim/` manifests, and both lock files.
- **Tests, docs and a sample flow**.

## Capabilities

### New Capabilities
- `backend/vectordb-chroma`: configuration, connection pool, collection lifecycle, writes, stale-chunk cleanup, error handling, enrichment and lineage for the Chroma provider.

### Modified Capabilities
- `backend/vectordb-operator`: `Input table contract` is qualified for providers that hold one vector per record.

## Non-goals

- Persistent mode, which is specified in `add-chroma-persistent-mode`.
- In-memory mode. Its data is lost when the process ends.
- Searching Chroma from the retrieval service (`add-retrieval-service`). Until a search adapter is added, retrieval records `provider_unsupported` for a Chroma store.
- UI fields for Chroma. A separate change adds them.
- Sparse vectors, binary vectors, and more than one dense vector column.
- Chroma embedding functions. docpipe always supplies the vectors.
- Reducing vector memory use in the shared operator, or changing how it handles failed deletions. Both affect every provider. The same goes for limits on the hosts and environment variables a flow may use.
- Changes to other vector store adapters.

## Impact

- **Users**: no change for existing flows. Chroma needs `pip install "docling-pipelines[chroma]"`.
- **Dependencies**: a trial resolution of both lock files adds packages and changes no existing version.
- **Security**: collections that store an embedding function are rejected, because docpipe supplies the vectors and does not trust stored settings. A self-hosted Chroma 1.x server does not check credentials itself. The docs say that a proxy must do so.
- **Other work**: the Pinecone (#960), SingleStore (#908) and Db2 (#990) pull requests touch the same registration code. The conflicts are additive, and none of them modifies `Input table contract`.
- **UI**: until the UI change ships, the panel shows its fallback fields for a `chroma` node. Flows can be written as JSON.
