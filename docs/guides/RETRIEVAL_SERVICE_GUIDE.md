# Retrieval Service Guide

Ask a question over a document set or a document library, and get the matching text back with an optional written
answer.

## Table of Contents

1. [Overview](#overview)
2. [Quick start](#quick-start)
3. [Vector store connections](#vector-store-connections)
4. [Embedding models](#embedding-models)
5. [Written answers](#written-answers)
6. [API](#api)
7. [Reading the response](#reading-the-response)
8. [Access control](#access-control)
9. [Deployment](#deployment)
10. [Troubleshooting](#troubleshooting)
11. [Limits and roadmap](#limits-and-roadmap)

## Overview

The retrieval service searches the vector stores your flows have already filled. It finds them through the
[data card](DOCUMENT_SET_DATA_CARD.md) of each document set, which records the store, the index and the embedding model
that every run used.

```mermaid
graph LR
    Q[Question] --> C[Read data cards]
    C --> E[Embed the question]
    E --> S[Search the stores]
    S --> A[Write an answer, optional]
    A --> R[Response]
```

OpenSearch, Milvus and Weaviate are supported. The service is off by default.

## Quick start

**1. Run a flow that ends with a `document_set` node.** Place it after the `vectordb` node, so the data card records the
store:

```text
ingest_source → extract_operator → chunker → embeddings → vectordb → document_set
```

**2. Enable retrieval** in `docling-pipelines-config.yaml`. This example searches a local Milvus and embeds the question
with Ollama:

```yaml
retrieval:
  enabled: true
  vector_stores:
    milvus:
      auth_type: "standalone"
      host: "localhost"
      port: 19530
  embeddings:
    allowed_models:
      litellm: ["openai/nomic-embed-text"]
    providers:
      litellm:
        api_base: "http://localhost:11434/v1"
        api_key: "${LITELLM_API_KEY}"
```

All settings and their defaults are in
[`docling-pipelines-config.yaml.example`](../../docling-pipelines-config.yaml.example).

**3. Restart the API server and check that it is ready:**

```bash
curl http://localhost:8080/v2/retrieval/readyz
```

**4. Ask a question:**

```bash
curl -X POST http://localhost:8080/v1/retrieval/search \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"query": "How long is the notice period?", "document_set_id": "550e8400-e29b-41d4-a716-446655440000"}'
```

## Vector store connections

`retrieval.vector_stores` tells the service where each store runs. The keys are the connection keys of the `vectordb`
operator's `provider_config`, so you can copy them from your flow.

**One cluster per provider:** write the settings directly under the provider.

```yaml
retrieval:
  vector_stores:
    opensearch:
      host: "localhost"
      port: 9200
      username: "${OPENSEARCH_USERNAME}"
      password: "${OPENSEARCH_PASSWORD}"
```

**Several clusters:** give each one a name. The name must match the `connection` label that the `vectordb` node sets.

```yaml
retrieval:
  vector_stores:
    weaviate:
      weaviate-prod:
        host: "weaviate.internal"
        port: 8080
        grpc_port: 50051
      weaviate-eu:
        host: "weaviate-eu.internal"
        port: 8080
        grpc_port: 50051
```

A provider block holds either settings or named connections. Mixing them is an error and keeps retrieval disabled.

### Which connection is used

| `connection` label on the data card | Connection that is searched |
|---|---|
| None | The settings written directly under the provider, or a connection named `default` |
| `weaviate-prod` | Only `weaviate-prod` |

If that connection is not configured, the store is skipped with the note `connection_not_configured`. The service never
tries another cluster instead.

### Credentials

Keep credentials in environment variables and refer to them as `${NAME}`. Only a value that is exactly `${NAME}` is
replaced. `$NAME`, `${NAME:-default}` and a placeholder inside a longer string are used as written.

If a variable is not set, only the connection that uses it becomes unavailable. `vault://` references are not resolved
here.

## Embedding models

The question must be embedded with the model that embedded the documents. Its ID comes from the data card, and so from
whoever wrote the flow. The server therefore loads only the models you list in `retrieval.embeddings.allowed_models`:

```yaml
retrieval:
  embeddings:
    allowed_models:
      litellm: ["openai/nomic-embed-text"]
      watsonx: ["ibm/slate-125m-english-rtrvr"]
```

- **Nothing is allowed by default.** A store whose model is not listed is skipped with the note
  `embedding_model_not_allowed`.
- IDs must match exactly. `["*"]` allows every model of that provider.
- The settings for reaching a provider go under `retrieval.embeddings.providers.<provider>`.

`litellm`, `watsonx` and `huggingface` are supported. For a local Ollama model use `litellm` with the ID
`openai/<model>`.

## Written answers

Without an `llm` block the service only returns the matching text. Add one to get an answer written from the best hits:

```yaml
retrieval:
  llm:
    provider: "litellm"
    model_id: "openai/llama3.1:8b"
    provider_config:
      api_base: "http://localhost:11434/v1"
      api_key: "${LITELLM_API_KEY}"
```

If the model fails, you still get the hits. `generated_text` is then `null` and `status` is `partial`.

The model is told to ignore instructions inside the documents. That lowers the risk of prompt injection but does not
remove it, so treat an answer over untrusted documents with care.

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/v1/retrieval/search` | Search and wait for the result |
| `POST` | `/v2/retrieval/search` | Start a search and get a `query_id` |
| `GET` | `/v2/retrieval/search/result/{query_id}` | Get the result of a started search |
| `GET` | `/v2/retrieval/healthz` | Liveness probe, no login needed |
| `GET` | `/v2/retrieval/readyz` | Readiness probe, no login needed |

The three search routes need the `viewer` role. They also exist with `advanced/search` in place of `search`, for
clients of the `retrieval-v2` API. The response has the same shape as that API, but is not guaranteed to be identical.

### Request body

| Field | Type | Description |
|---|---|---|
| `query` | string | The question, 1 to 2,048 characters. Required |
| `document_library_id` | string | Library to search |
| `document_set_id` | string | Document set to search |
| `asset_id` and `asset_type` | string | The same choice in another form; `asset_type` is `document_library` or `document_set` |
| `search_config.limit` | integer | Hits per store, 1 to 100. Defaults to `retrieval.default_limit`. `searchConfig` works too |
| `disable_cache` | boolean | Search again even if the answer is cached |

Name exactly one target. Other fields are ignored, including `container_id`, `container_type`,
`search_inference_config` and `evaluate`.

### Search in the background

Start the search:

```bash
curl -X POST http://localhost:8080/v2/retrieval/search \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"query": "How long is the notice period?", "document_library_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7"}'
```

```json
{"query_id": "0b0f6b0e-7a37-4c1c-9d8b-0c7a8f1f5a51", "status": "pending"}
```

Then poll `/v2/retrieval/search/result/{query_id}` as the same user. It answers `202` while the search is running and
`200` with the result when it is done.

By default a result is kept for 15 minutes and up to 100 searches can be pending. Change this under
`retrieval.async_queue`. Pending searches and results are lost when the server restarts.

### Errors

| Status | When |
|---|---|
| `400` | The question is blank or too long, the limit is out of range, or there is not exactly one target |
| `401` | No valid token |
| `404` | The document set, library or `query_id` does not exist. An expired search and one started by another user look the same |
| `500` | The search failed; the cause is in the server log. A background search for an unknown target ends here too |
| `503` | Retrieval is disabled (`retrieval_disabled`) or too many searches are pending (`retrieval_queue_full`) |

## Reading the response

```json
{
  "request_id": "5a2f7c1e-2f0f-4c0e-8d55-3b1a2e9f7c10",
  "status": "partial",
  "execution_time": 412,
  "generated_text": "The notice period is three months.",
  "results": [
    {
      "source": "vector",
      "data": [
        {"document_id": "9f2c", "text": "Either party may terminate with three months' notice.", "score": 0.82}
      ],
      "metadata": {"document_set_id": "550e8400-e29b-41d4-a716-446655440000"}
    }
  ],
  "additional_info": {"notes": ["connection_not_configured"]}
}
```

`results` has one entry per store that found something, and `execution_time` is in milliseconds. Compare scores only
within one entry, because stores calculate them differently.

| `status` | Meaning |
|---|---|
| `success` | Everything that could be searched was searched |
| `partial` | Something was left out; the notes say what |
| `error` | Every store that was tried failed. The HTTP status is still `200` |

| Note | Meaning |
|---|---|
| `no_vector_store` | A document set has no vector store on its data card |
| `no_stores_found` | None of the document sets has a vector store, or the library is empty |
| `no_stores_attempted` | There are stores, but all of them were skipped |
| `store_failed` | A store returned an error or timed out |
| `connection_not_configured` | The store's connection is missing in `retrieval.vector_stores`, or a variable it uses is not set |
| `provider_unsupported` | The service cannot search this kind of store |
| `no_embedding_model` | The data card records no embedding model for the store |
| `embedding_type_unsupported` | The store holds vectors the service cannot search, such as binary ones |
| `embedding_model_not_allowed` | The model is not in `retrieval.embeddings.allowed_models` |
| `embedding_conflict` | Flows used different models for the same store, so its hits may be poor |
| `acl_protected_store_skipped` | The document set is protected, and the store cannot filter by user |
| `document_set_limit` | The library has more sets than `retrieval.max_document_sets`; only the first ones were searched |

Notes never name a store, host or model. Those details are not returned to callers.

## Access control

Any user with the `viewer` role can search any library and any document set. What they get back depends on whether the
document set is protected.

A document set is **protected** unless its data card says `propagate_source_acls: false`. A set whose card has no value
yet counts as protected. An editor can declare it open through the
[data card API](DOCUMENT_SET_DATA_CARD.md#access-control-flag).

| Store | Protected document set |
|---|---|
| OpenSearch | Returns only the chunks whose `allowed_users` column names the caller. The column must be mapped in the `vectordb` node |
| Milvus, Weaviate | Skipped with the note `acl_protected_store_skipped` |

Three things to know:

- **Do not share an index between a protected and an open document set.** The index does not record which set a chunk
  came from, so a search on the open set could return protected chunks. Give a protected set its own index, or turn on
  access control for every set that shares it.
- **With authentication disabled** there is no user to match, so a protected document set returns no hits.
- **OpenSearch indexes built with the `nmslib` engine** cannot be filtered, so a protected set in one counts as
  `store_failed`. Use another engine, such as `lucene` or `faiss`.

## Deployment

**Route the paths.** The retrieval routes are outside `/api`, and the web UI's proxy forwards only `/api/*`. Configure
your ingress to send `/v1/retrieval/*` and `/v2/retrieval/*` to the API server.

**Several replicas need sticky routing.** Background searches live in the memory of the replica that started them, so a
poll must reach the same replica. The synchronous route has no such need. The cache is also per replica.

**Tune the load.** `retrieval.max_concurrent_searches` limits the store searches running at once in one server process,
across all requests. `retrieval.search_timeout_seconds` applies to each store.

**Monitoring.** With [telemetry](TELEMETRY_SETUP.md) enabled, every search is recorded as a `retrieval.search` span and
in the metrics `retrieval.search.count` and `retrieval.search.duration`. Questions, user names and store names are not
recorded.

## Troubleshooting

| Problem | What to check |
|---|---|
| `503 retrieval_disabled` although `enabled` is `true` | The configuration is invalid. Look for `Retrieval stays disabled` in the server log, fix the field it names, and restart |
| `no_stores_found` | The `document_set` node must come after the `vectordb` node. A new library is empty until you add document sets to it |
| `connection_not_configured` | Compare the `connection` label on the data card with the names in `retrieval.vector_stores`, and check that the environment variables are set |
| `embedding_model_not_allowed` | Add the exact `model_id` from the data card to `retrieval.embeddings.allowed_models` |
| `acl_protected_store_skipped` on data that is not confidential | Set `propagate_source_acls` to `false` on the data card. This is refused once the flag is `true` |
| Polling returns `404` for a search you just started | The poll reached another replica or was made by another user, or the server was restarted |

## Limits and roadmap

The service searches vector stores only. There is no reranking model, and no permission check per library. SQL questions
over document sets are the next step. See the
[roadmap](../../openspec/changes/add-retrieval-service/design.md#roadmap-not-specified-here) for this and later ideas.
