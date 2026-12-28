# Document Set Data Card

## Table of Contents

1. [Overview](#overview)
2. [Structure](#structure)
3. [What is recorded](#what-is-recorded)
4. [What is never recorded](#what-is-never-recorded)
5. [How runs accumulate](#how-runs-accumulate)
6. [Curating the descriptive fields](#curating-the-descriptive-fields)
7. [The connection label](#the-connection-label)
8. [Resolving derivatives](#resolving-derivatives)
9. [Concurrency](#concurrency)
10. [Relation to the enterprise data card](#relation-to-the-enterprise-data-card)
11. [Troubleshooting](#troubleshooting)

## Overview

A data card is a provenance record that every document set carries. Each time a flow writes to the set through the
[`document_set` operator](../operators/storage/document_set_readme.md), the operator records which flow, job and run
wrote, which operators ran upstream, where the data came from, how it was chunked and embedded, and which vector store
it was indexed into. A curator adds descriptive fields (`purpose`, `summary`, `curator`, `language`,
`collection_criteria`) and can declare whether source access control lists are propagated.

The card answers "where did this document set come from, and what is it safe to do with it" without opening a flow
definition. It is read-only for the pipeline parts and editable for the descriptive parts.

## Structure

The card has seven top-level fields. The first six are descriptive, and `flows` is recorded by runs.

| Field | Type | Written by | Description |
|---|---|---|---|
| `purpose` | string or null | curator | Why the document set exists |
| `summary` | string or null | curator | What the document set contains |
| `curator` | object or null | curator | `{id, type}` of the person or group that curates the set |
| `language` | string or null | run, then curator | Most frequent detected language; see [Language](#language) |
| `collection_criteria` | string or null | curator | How the documents were selected |
| `propagate_source_acls` | boolean or null | run, then curator | Whether source access control lists are propagated; see [Access control flag](#access-control-flag) |
| `flows` | list | runs | Flows that wrote to the set, each with jobs and runs |

The `flows` section nests flow, job and run:

```json
{
  "purpose": "Support knowledge base",
  "summary": null,
  "curator": {"id": "jane.doe", "type": "user"},
  "language": "en",
  "collection_criteria": null,
  "propagate_source_acls": false,
  "flows": [
    {
      "type": "docpipe_flow",
      "details": {
        "id": "5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11",
        "name": "support-ingest",
        "jobs": [
          {
            "id": "job-1",
            "name": null,
            "documents": {"input_count": 120, "processed_count": 120, "input_size": null, "processed_size": null},
            "runs": [
              {
                "id": "run-1",
                "executed_at": "2026-04-01T11:00:00Z",
                "duration": 42,
                "operators": [
                  {
                    "type": "ingest_source",
                    "node_id": "node_ingest",
                    "name": "Ingest",
                    "sources": [{"input": "s3", "name": "support-bucket", "paths": ["articles/"]}],
                    "embeddings": [],
                    "chunk_details": null,
                    "derivative_store": null
                  },
                  {
                    "type": "chunker",
                    "node_id": "node_chunk",
                    "name": "Chunk",
                    "sources": [],
                    "embeddings": [],
                    "chunk_details": {"type": "hybrid", "size": 512},
                    "derivative_store": null
                  },
                  {
                    "type": "embeddings",
                    "node_id": "node_embed",
                    "name": "Embed",
                    "sources": [],
                    "embeddings": [
                      {
                        "type": "dense",
                        "provider": "watsonx",
                        "model_id": "ibm/slate-125m-english-rtrvr",
                        "feature": "embeddings",
                        "dimension_size": 768
                      }
                    ],
                    "chunk_details": null,
                    "derivative_store": null
                  },
                  {
                    "type": "vectordb",
                    "node_id": "node_index",
                    "name": "Index",
                    "sources": [],
                    "embeddings": [],
                    "chunk_details": null,
                    "derivative_store": {
                      "name": "opensearch",
                      "path": "support_v1",
                      "connection": "opensearch-prod",
                      "add_sparse_vector": false,
                      "similarity": "cosine",
                      "feature_mappings": null
                    }
                  }
                ]
              }
            ]
          }
        ]
      }
    }
  ]
}
```

## What is recorded

For each run the operator lists the nodes upstream of the `document_set` node, plus any `vectordb` node downstream of
it with the `embeddings` nodes on the way there, and any `entity_store` node downstream of it, in flow order. A
`vectordb` or `entity_store` node on a sibling branch is not listed.

| Operator | What the card holds |
|---|---|
| `ingest_source` | Provider name and location: bucket, drive, host, folder or path. URLs are reduced to scheme, host, port and path |
| `chunker` | Chunk type and size |
| `embeddings` | Provider (default `litellm`), model ID, source column, vector dimension, and `dense` or `binary` |
| `vectordb` | Store provider, index or collection name, the `connection` label, `add_sparse_vector`, `similarity`, and `feature_mappings` when the node sets them |
| `entity_store` | In `derivative_store`: the backend as `name`, and `entities` with the name and path of every entity table that the documents are written to. The list is empty when `entity_curation` runs after the `document_set` node |
| other operators | Type, node ID and name only |

`similarity` is what the flow asks for: `cosine`, `inner_product`, `l2`, `manhattan`, `hamming` or `jaccard`, or the
default of the store when the node sets none. An index that existed before the run can use another one.

The run header holds the start time (`executed_at`, UTC), the duration in whole seconds, and the job's document counts
(the rows the `document_set` node received and stored).

## What is never recorded

The card is built from an allowlist of named fields. It never copies a node configuration, so it never holds:

- credentials of any kind (access keys, secret keys, API keys, tokens, passwords, client secrets)
- connection parameters such as hosts, ports and URIs of a vector store
- a `vault://` reference or the value it resolves to. A reference in a location field is skipped, so the card does not
  show that the field was a reference
- the user info, query string or fragment of a URL
- a `${VAR}` placeholder that has been expanded. A placeholder is kept as written, never resolved

Any authenticated viewer can read the card, and it shows storage locations (bucket, index and path names). These are
the same values a viewer can already read in the flow definitions through `GET /api/v1/flows`.

## How runs accumulate

- **One run, one entry.** A run is identified by its job run ID. A run that arrives in several micro-batches updates
  the same entry, and the job's document counts are summed across the batches. Re-recording does not duplicate the run
  and keeps the original `executed_at`.
- **Several runs.** Each new job run adds an entry under its job. A flow that runs repeatedly keeps one flow entry with
  many runs.
- **Several flows.** A second flow that writes to the same set gets its own entry under `flows`.
- **Retention.** Each flow keeps its 50 most recent runs. Older runs are dropped, and a job left with no runs is
  removed. A run whose `executed_at` cannot be read counts as the oldest.
- **Flow identity.** A run is filed under the stored flow ID that the REST API, the CLI or `DocpipeFlowManager` passes
  in, or under a `flow_id` the flow declares. A flow that has neither is keyed by its name, so running it again adds a
  run to the same flow entry.

A recording never changes `purpose`, `summary`, `curator` or `collection_criteria`.

### Language

`language` is the most frequent `lang_name` other than `UNKNOWN` in the stored rows, when a `lang_detect` operator is
upstream. Only the first detection is kept: a later run with a different dominant language does not change it. Set it
by hand with `PATCH`, or clear it with `null` so that the next run fills it again.

### Access control flag

`propagate_source_acls` has three states, and a consumer must treat them differently:

| Value | Meaning |
|---|---|
| `true` | A run of a flow with an `acl_operator` wrote to the set. The set is access controlled |
| `false` | Runs were recorded and no flow had an `acl_operator`, or a curator declared the set unprotected |
| `null` | Unknown: no run with a usable flow definition has been recorded, and nobody has declared it |

Document sets written before the data card existed read as `null`, because nothing recorded how they were written. A
consumer must not read `null` as "not protected".

The flag is never lowered. A run can raise `null` or `false` to `true`, but never lowers `true`. A curator can set `true`
at any time, and can set `false` only while the stored value is `null` or `false`. `PATCH` with `true` changed to
`false` returns `409`, and `PATCH` with `null` returns `400`. A set recorded as protected therefore stays protected. This
prevents one editor request from exposing an access-controlled set to every reader. The `acl_operator` check covers the
whole flow definition, including nodes on sibling branches, so it errs towards protected.

When a flow with an `acl_operator` writes to a document set, the operator raises the flag to `true` and saves it
**before** the rows are written. This step is required: if the flag cannot be saved, the node fails and no row is
written. Every other part of the card is recorded after the rows are stored and is best effort. A failure there never
fails the node, so a failed card write cannot leave protected rows visible while the flag still reads `false`.

If you turn on ACL for a flow that has already run, delete the older derivatives and document sets it wrote: they were
stored without ACL, and the flag only protects what is written after it is raised. A derivative that more than one
document set shares (the same vector index or collection) is protected only when it belongs to one set, or when every
set that shares it has ACL enabled.

## Curating the descriptive fields

Use the REST API. `GET` is open to every authenticated role. `PATCH` needs the `editor` role and is audited as
`document_set.data_card.update`; the audit record names the user and the document set, and never holds a field value.
A request that is refused before the update is attempted, such as a body with an unknown field or a caller without the
`editor` role, is rejected by the API and is not audited by this record. A `404` or `409` from the update is audited.

```bash
curl -X PATCH "http://localhost:8000/api/v1/document-sets/$SET_ID/data-card" \
  -H "Content-Type: application/json" \
  -d '{"purpose": "Support knowledge base", "curator": {"id": "jane.doe", "type": "user"}}'
```

| Rule | Behavior |
|---|---|
| Omitted key | Left unchanged |
| Explicit `null` | Clears `purpose`, `summary`, `curator`, `language` or `collection_criteria` |
| `flows` or any unknown key | `400`, nothing changes |
| `propagate_source_acls` | `true` or `false` only; see [Access control flag](#access-control-flag) |
| Limits | `purpose`, `summary`, `collection_criteria` up to 10000 characters; `language` up to 64; `curator.id` and `curator.type` up to 256 |

A set that has no card gets one on the first `PATCH`. `GET` of a set no run has written to returns `200` with null
descriptive fields and an empty `flows` list.

Flow names in a `GET` or `PATCH` response are refreshed from the flow service, so a renamed flow shows its current
name. A deleted flow, or a failed lookup, shows the name recorded at run time. The stored card is not changed by
reading. The card is not part of `GET /api/v1/document-sets/{id}`; call the data card route.

See [Document Sets REST routes](../api/REST_API_SERVER.md#document-sets--apiv1document-sets) for the route table.

## The connection label

Two flows can write to different clusters of the same provider, and the card records no host. The optional
`connection` parameter of the [`vectordb` operator](../operators/vectordb/vectordb_readme.md) is a label that names
the cluster, for example `opensearch-prod`. It does not change which host the operator connects to. The card records it
as `derivative_store.connection`, and a card without it means the default connection for that provider.

The label must match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`. A URL, a `${VAR}` placeholder or a `vault://` reference is
refused at flow validation. A stored flow with an explicit value that does not match is not recorded: that `vectordb`
node gets no `derivative_store` in the card, because a null label reads as the default connection and could route the
store to the wrong cluster. A node that sets no label is recorded with `connection` null.

## Resolving derivatives

`DerivativeResolverPort` answers "where is the searchable data of this document set" for in-process consumers. It reads
the card on every call and stores nothing. No REST route returns the result.

- **Stores:** the `vectordb` entries of the latest run of each flow. The same provider, connection, and path is returned
  once, from the newest run.
- **Connection label:** passed on as recorded. `null` stays `null`.
- **Embedding model:** the first `embeddings` entry the store maps, or else the nearest one before it.
- **Index columns:** only names from explicit `feature_mappings`. Everything else is `null`.
- **Conflicts:** reported when flows recorded different models or dimensions for one store. A value that was not
  recorded is not a conflict.
- **Access control:** a set counts as protected unless `propagate_source_acls` is `false`, so a set without a card is
  protected.

When a library is resolved, document sets that were deleted but are still listed in it are left out.

## Concurrency

Writes to one document set's card are serialized by a per-set lock, so concurrent micro-batches of the same run, and a
metrics refresh racing a recording, do not lose entries. The lock is held in one process. With several API replicas or
process workers writing to one document set, two writers can overwrite each other's change. What is lost depends on the
writer:

| Writer | After a lost update |
|---|---|
| A run entry | Heals: the next micro-batch of the same run writes it again. A job with a single batch has no later batch, so nothing writes it again there |
| A `PATCH` edit | Does not heal. A stale write from another process can replace the edit, and nothing writes it again |
| A raise of `propagate_source_acls` | Does not heal. The raise happens once before the rows are written, so a stale write can put the old value back |

The ACL flag is the case that matters most. Until the asset repository gets a row-level lock or an optimistic version
column (a tracked follow-up), a deployment with several API replicas or process workers that write to the same document
set should check the flag after a run and after a `PATCH` that sets it.

## Relation to the enterprise data card

The field names match the enterprise data card (`purpose`, `summary`, `curator`, `language`, `collection_criteria`,
`propagate_source_acls`, `flows`), so a card can be read by both. OSS does not model enterprise-only concepts such as
`resource_key`, container or source asset identifiers, or entities. A card that carries them loads, and the unmodelled
keys are dropped when it is saved again.

OSS adds these fields, which an enterprise card loads as null:

- `embeddings[].provider`
- `derivative_store.add_sparse_vector`
- `derivative_store.connection`
- `derivative_store.similarity`

`derivative_store.feature_mappings` is modelled as the enterprise card has it: a list of `{feature_name,
mapped_column_name}` items, recorded as written on the `vectordb` node and null when the node sets none. The
`propagate_source_acls` field is three-state (`true`, `false`, `null`) in OSS. Flows written by OSS have the type
`docpipe_flow`, and enterprise values such as `ibm_udp_flow` are preserved when loaded.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `flows` is empty | No run has written to the set since the card was introduced, or the flow has no `document_set` node | Run the flow again. A run records itself after the rows are stored |
| `operators` is empty for a run | The operator ran without a flow definition, for example in a unit test | Run the flow through the CLI, the API or `DocpipeFlowManager` |
| `data_card_status` is `failed` in the node metadata | Recording raised an error; the data was stored | Read `data_card_error` for the exception class, check the node log. The next run records again |
| The node fails before storing any row, in a flow with an `acl_operator` | The ACL flag could not be saved, so the write was refused | Check the repository and the node log, then run the flow again. No rows were written |
| `PATCH` returns `409` | `propagate_source_acls` is `true` and the request sets `false` | By design. The flag is never lowered |
| `PATCH` returns `400` | The body has `flows`, an unknown key, a value over its limit, or `propagate_source_acls: null` | Send only the descriptive fields within their limits |
| The card has no `derivative_store` for a `vectordb` node that sets `connection` | The label does not match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, so the store is left out of the card | Use a short label without URLs, placeholders or references, then run the flow again |
