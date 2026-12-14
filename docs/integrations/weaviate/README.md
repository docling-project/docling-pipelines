# Weaviate integration

Use the Docling Pipelines VectorDB operator (`provider: "weaviate"`) to index document text and embeddings in Weaviate.

## Choose a setup

| Setup | Start here |
| --- | --- |
| Try locally | Follow the [local Docker walkthrough](../../../USER_GUIDE_PIPELINE_SETUP.md#alternative-weaviate-server-with-docker) and run the [Weaviate sample flow](../../../sample_flows/vectordb/weaviate_integration.json). The fixture allows anonymous access and binds to loopback; do not use it for deployment. |
| Connect to an existing server | Use [TLS and an API key with a custom endpoint](tls_api_key.md). The guide covers server and proxy setup, self-signed and publicly trusted certificates, and UI and CLI instructions. |
| Use Weaviate Cloud | Follow the [Weaviate Cloud example](../../operators/vectordb/vectordb_readme.md#example-8--weaviate-cloud-with-an-api-key). Use `connection_type: "cloud"` with the cluster URL and an API key reference. |

For a custom endpoint, both HTTP and gRPC must be reachable from the backend and workers. When you use credentials,
both connections must use TLS. See the
[VectorDB operator reference](../../operators/vectordb/vectordb_readme.md#weaviate-provider_config-fields)
for server compatibility, collection requirements, and configuration fields.

## Index and search

For the standard pipeline, keep the Embeddings operator and use dense embeddings with BM25 for hybrid search. Weaviate
uses the searchable text property for BM25; Docling Pipelines does not store a separate sparse vector. See
[Sparse (BM25) mode](../../operators/vectordb/vectordb_readme.md#sparse-bm25-mode-weaviate) for the keyword and hybrid
verification example and the in-memory chunk requirement for keyword-only indexing.

TLS protects the connection, and the API key authenticates the client to Weaviate. Neither enables the Docling
Pipelines [document-level ACL retrieval API](../../api/ACL_DOCUMENT_RETRIEVAL.md), which is backed by OpenSearch.
