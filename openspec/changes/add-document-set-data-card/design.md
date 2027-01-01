## Context

`DocumentSet` already carries a `data_card` field. It is a flat dataclass (`flow_id`, `flow_name`, `job_id`,
`job_run_id`, `operators`, `lineage_metadata`), serialized by `DocumentSet.to_dict()` and persisted for free by every
asset repository (DuckDB, Postgres, local). Nothing writes it and no route returns it.

The `document_set` operator runs at the end of a flow. At that point it holds:

- the operator config, which already contains `job_id`, `job_run_id`, the whole `global_config`, and
  `flow_definition` (the compiled DAG: nodes with `id`, `name`, `operator`, `config`, `input_edges`, plus the flow
  `name`);
- the stored `pa.Table`, which includes `embeddings` and `lang_name` columns when upstream operators produced them;
- access to `JobStatsService` through `get_default_factory().create_job_stats_service()` (as `document_classifier`
  already does) for the start time of the run only. The document counters are not read from it (D7).

The enterprise product models the same record as `DocumentSetDatacard` with `flows[] -> jobs[] -> runs[] -> operators[]`.
OSS adopts the field names and drops everything that depends on a catalog (resource keys, container IDs, asset
relationships).

**Secret handling on `main`.** `backend/secret-management` is in force. The executor resolves `vault://` references
only in the node's own declared secret-capable fields (`prepare_operator_config`). The flow definition that sits in the
operator config therefore still holds every other node's references as written. Naming fields (index, collection, path
and prefix) cannot hold a reference at all, and connection-identity fields (bucket, host) can.

## Goals / Non-Goals

**Goals**

- Every successful `document_set` write leaves a provenance entry in the card, with no operator parameter on
  `document_set` and no change to the table contract.
- The card loads and re-serializes enterprise-shaped JSON without losing documented fields.
- No secret, host, or credential can reach the card, by construction (allowlist, not denylist).
- A recording problem never fails a pipeline.
- Descriptive fields can be curated over REST without being clobbered by later runs.
- A consumer can tell which configured cluster holds a vector index, without the card holding a host.

**Non-Goals**

See the proposal: no enterprise change, no CAMS concepts, no derivatives view, no entity store recording, no byte
sizes, no cross-process locking, no opt-out parameter.

## Decisions

### D1. Nested dataclasses in the domain layer, lenient `from_dict`

`domain/models/data_card.py` is rewritten with plain dataclasses, one per level: `DataCard`, `DataCardCurator`,
`DataCardFlow`, `DataCardFlowDetails`, `DataCardJob`, `DataCardDocuments`, `DataCardRun`, `DataCardOperator`,
`DataCardSource`, `DataCardEmbedding`, `DataCardChunkDetails`, `DataCardDerivativeStore`. Each has `to_dict()` and a
`from_dict(*, data)` classmethod.

- `from_dict` reads only known keys, ignores the rest, and tolerates missing keys and wrong container types (a
  non-list `flows` becomes an empty list). The former flat keys therefore load as an empty card.
- `to_dict()` emits only documented keys. Null values are emitted so the stored shape is stable.
- The domain layer stays free of Pydantic and framework imports, matching `DocumentSet`.

**Alternative rejected: reuse the enterprise Pydantic model.** It lives in a private repository, pulls CAMS-shaped
fields (`resource_key`, `container_id`) and would make OSS depend on enterprise releases.

### D2. Field naming mirrors enterprise; extra enterprise fields are ignored

Field names follow the enterprise schema (`purpose`, `summary`, `curator`, `language`, `collection_criteria`,
`propagate_source_acls`, `flows`). Enterprise-only fields such as `resource_key`, `container_id`, `container_type`,
`source_asset_id`, `vector_params`, `schema_definition`, `entities`, and `link_names` are not modelled.
A card that carries them loads, and the unmodelled keys are dropped on re-serialization. The "round trip" requirement
therefore speaks of *documented* fields, and a contract fixture pins exactly which fields those are.

**`feature_mappings` is modelled.** The enterprise `derivative_store` carries `feature_mappings`. OSS models it as a
list of `{feature_name, mapped_column_name}` items, the same shape as the `vectordb` operator's `feature_mappings`
parameter. It is the only reliable record of which index column holds the vector, the document id, the text, and the
`allowed_users` list. The embedding `feature` on an `embeddings` entry is the *source table column*, not the index
field, so a consumer must never use it as one. Loading is lenient: a non-list value loads as null and items that are
not objects are dropped.

**Three fields go beyond the enterprise schema.** `embeddings[].provider`, `derivative_store.add_sparse_vector`, and
`derivative_store.connection` are OSS additions. A consumer that reads the card to run retrieval needs all three:
without `provider` it must fall back to a configured default embedding provider, without `add_sparse_vector` it must
inspect the live index schema to choose between hybrid and dense-only search, and without `connection` it cannot tell
two clusters of the same provider apart (D3). All three are non-secret values the operators already hold or accept.
An enterprise card loads with all three null, and an enterprise reader that ignores unknown keys is unaffected.
`provider` reads the node's own `provider` key, not `provider_config`, which may hold credentials.

`FlowItem.type` for OSS-written entries is `docpipe_flow`. Enterprise values (`ibm_udp_flow`,
`ibm_unstructured_data_curation`) are preserved when loaded.

### D3. Named vector store connections

Two flows can write to different clusters of one provider (two OpenSearch hosts). The card records no host, so a
consumer could not tell which cluster holds an index, and identical index names on two clusters would return wrong
results without an error. The decision, agreed in the review of the original data card and retrieval proposals:

- The `vectordb` node accepts an optional, non-secret `connection` string, for example `opensearch-prod`. It is a
  label. The operator does not use it for writing, and it does not change which host the operator connects to.
- The builder records it as `derivative_store.connection`. A card without it means "the default connection for that
  provider".
- The label is a naming value, not a credential, so `backend/secret-management` rejects a `vault://` reference in it
  at validation, and `vectordb` validation requires the label to match `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, so a URL, a
  `${VAR}` placeholder or a typo with credentials in it is refused at flow validation instead of reaching the card. The
  builder re-checks the same pattern for flows that were stored or run with validation disabled, and omits the
  derivative store of a node whose explicit `connection` does not match. It does not record null there, because retrieval
  reads a missing connection as `default`, so a null recorded for a typo would route the store to the wrong cluster. The pattern is the one `add-retrieval-service` requires of connection names in its config,
  so every recordable label can be configured.
- The mapping from `(provider, connection)` to a real cluster, and its credentials, belong to the consumer's own
  configuration (see `add-retrieval-service`). The card never carries them.

**Alternatives rejected.** Resolving the connection from the flow snapshot through flow, run and node ID: the snapshot
save is best effort, can be missing, and ties a consumer to job storage. Recording a hash of host and port: node
configs hold unresolved `${VAR}` and `vault://` hosts, and `localhost` differs from `127.0.0.1`, so the hash would not
match the consumer's configuration. Recording the host: breaks the no-host guarantee (D6).

### D4. Application service owns the read-modify-write

`DataCardService` lives in `core/assets/document_sets/application/services/data_card_service.py`. It depends on the
`AssetRepository[DocumentSet]` port only.

```python
class DataCardService:
    def __init__(self, *, repository: AssetRepository[DocumentSet]) -> None: ...
    def get_card(self, *, document_set_id: str) -> DataCard
    def record_run(self, *, document_set_id: str, run: DataCardRunRecord) -> DataCard
    def update_descriptive_fields(
        self, *, document_set_id: str, updates: dict[str, Any], actor: ActorContext
    ) -> DataCard
```

`DataCardRunRecord` is a small value object carrying `flow_id`, `flow_name`, `job_id`, the built
`DataCardRun`, the `documents_received` and `documents_stored` counts of this recording, and the derived `language` and `propagate_source_acls`. It is defined in the
application layer so that the operator layer builds it and the service merges it. The service does not know about
operators, DAGs, or pyarrow.

`record_run` does the following under the lock for that document set:

1. `find_by_id`, then take `document_set.data_card` or a new empty card.
2. Find or create the flow by `details.id`, then the job by `id`, then the run by `id`.
3. Replace the run if present (preserving its `executed_at` and adding this recording's counts to the job's
   `documents`), otherwise append it (and set the job's `documents` to this recording's counts).
4. Apply retention (D7).
5. Set `language` only if it is null. The first batch that detects a language therefore fixes it for the set: a later
   batch or run with a different dominant language does not change it, and a curator corrects it by `PATCH`. Merge `propagate_source_acls` as: true replaces null and false, false replaces null,
   and true is never lowered (D5).
6. `repository.update(asset=document_set)` and return the card.

`update_descriptive_fields` receives only the keys the caller sent (`model_dump(exclude_unset=True)`) and applies only the
six allowed ones. A key sent as null clears `purpose`, `summary`, `curator`, `language` or `collection_criteria`. A cleared
`language` is filled by the next run, since recording sets `language` while it is null. `propagate_source_acls` follows the
recording rule that true is never lowered: true is always accepted, false only while the stored value is null or false, and
null is refused. Lowering raises a new `DocpipeException` subclass that the route maps to 409. Without this, any editor
could expose an ACL-protected set to every viewer by one `PATCH`, which the recording merge deliberately prevents. A set
that was recorded as protected by mistake stays protected until it is recreated; failing closed is the intent. It is decorated with
`@audited(action="document_set.data_card.update", target=lambda a: str(a["document_set_id"]))` from
`docpipe.utils.infrastructure.audit`, the same pattern as `ProjectService` and `FlowService`. That decorator needs the
keyword-only `actor` argument, which is why it is part of the signature. `record_run` is not audited: it is a system
write by the `document_set` operator, not a caller action.

**Why the service reuses `repository.update`:** it already validates, checks name conflicts, bumps `updated_at`, and
works for all three adapters. No new port method and no schema change.

**Concern: `updated_at` moves on every recorded run.** That is acceptable and arguably correct, because the card is part
of the asset. The `document_set` operator already updates the set on every store.

### D5. Operator layer: `DataCardRunBuilder`

A pure module `core/operators/document_sets/data_card_run_builder.py`, with static methods, no I/O, and no repository
access. Input: the operator config, the stored table, and the run start time (or null). Output: a `DataCardRunRecord`.

**DAG walk.** From the `document_set` node (found by `config["id"]`, falling back to `node_id`), walk `input_edges`
(`node_id_ref`) breadth-first, collecting every ancestor. Visited set, so a diamond is listed once. Branches that feed a
`merge` are naturally included because `merge` has several input edges.

**Derivative sinks downstream of the node.** A walk in the opposite direction (over the reverse of `input_edges`)
collects the descendants of the `document_set` node, and of those only nodes whose operator is `vectordb` are kept.
This covers flows such as `sample_flows/advanced/branching_dual_embeddings_with_ingest_report.json`, where the vector index is written
after the document set (`document_set -> vectordb`). Other descendants are not listed. The card describes the flow as
declared, so a downstream sink is listed even if it has not run yet when the card is recorded. A node that is neither an
ancestor nor a kept descendant, such as a `vectordb` on a sibling branch, is excluded. This is a known gap, and a
consumer treats a sibling-branch store as not derived from the set.

The kept nodes (ancestors, then kept descendants) are sorted topologically over the whole definition (Kahn) so output
is upstream to downstream and deterministic; ties are broken by the order nodes appear in the definition. Every
`embeddings` entry that feeds a `vectordb` entry therefore appears before it, which is what a consumer relies on to pair
the two.

If `flow_definition` is missing, not a dict, has no `dag`, or the node is not found, the builder returns an empty
`operators` list. This is the "missing flow definition" requirement, and it is also what a direct operator unit test
sees.

**Flow identity.** `job_id` and `job_run_id` come from the operator config, overlaid by the session. `flow_id` comes from the operator config only, which the entry points fill: the REST job service passes the stored flow's ID, and the CLI and `DocpipeFlowManager` pass only a `flow_id` the flow file declares. The compiled flow definition is not a source, because the authoring compiler mints a random `flow_id` for a flow that has none, and a random ID would file every run under a new flow. The flow name is read from
the `name` of the flow definition in the operator config (falling back to `flow_name`, the authoring-format key, as the
Prefect adapters do), which every orchestrator path (Python, Prefect batch,
Prefect thread pool) already places there. When `flow_id` is empty (an ad-hoc CLI run or a library run with an inline flow), the builder
uses the flow name as the flow key and records `id` equal to that name, so the card still has a stable key. A flow
without a name uses the literal `"unknown-flow"`. OSS has no job entity with a name, so a recorded job's `name` is
always null and its `id` is the job ID. No change to `SessionInfo` or the orchestrators is needed; the entry points only add `flow_id` to the operator parameters they already pass.

**Per-operator details (allowlist).** A dispatch table keyed by operator short name; unknown operators yield only
`type`, `node_id`, `name`.

| Operator | Recorded | Source of values |
|---|---|---|
| `ingest_source` | `sources[0]` = `{input: provider, name, paths}` | provider-specific location keys only under `provider_config` (see D6) |
| `chunker` | `chunk_details = {type, size}` | `chunk_type`, `chunk_size` in node config |
| `embeddings` | `embeddings[0] = {type: "dense" \| "binary", provider, model_id, feature, dimension_size}` | node `provider` (lower-cased as the operator does, default `litellm`); `provider_config.model_id`; `embeddings_column` (default `embeddings`); dimension from the stored table |
| `vectordb` | `derivative_store = {name: provider, path: index_name or collection_name, connection, add_sparse_vector, feature_mappings}` | `provider`, `provider_config.index_name` / `collection_name`, the node's `connection` label, effective sparse mode (see below), the node's `feature_mappings` parameter when it is a non-empty list, otherwise null |
| `lang_detect`, `acl_operator` | `type`, `node_id`, `name` only | used for derived fields |

**Feature mappings are recorded as written, never computed.** Default mappings (`id` to `document_id`, vector to
`vector_embeddings`, and so on) depend on the features that reach the node at run time, which the builder cannot see.
When the node sets no mappings, `feature_mappings` is null and a consumer applies the `vectordb` operator defaults. A
mapping entry is kept only when both `feature_name` and `mapped_column_name` are strings; the values are column names
and are not secrets. The `allowed_users` column is "known" only when an explicit mapping names it. Note that when an upstream
`acl_operator` is used and `feature_mappings` is omitted on `vectordb`, the store is recorded with `feature_mappings: null`,
and retrieval fails closed by skipping the store (`acl_protected_store_skipped`) unless an explicit mapping for `allowed_users`
is configured.

**Effective sparse mode.** `add_sparse_vector` is not a single key. The vectordb operator copies the node-level
`add_sparse_vector` over the same key in `provider_config` when the node sets it (so the node wins), the Milvus and
Weaviate adapters read it from `provider_config`, and Milvus also enters sparse mode from `provider_config.vector_mode`
equal to `sparse`. Following the Milvus adapter resolution order (`_resolve_vector_mode`), for the `milvus` provider only, explicit
`vector_mode` in `provider_config` takes precedence over boolean flags (`vector_mode == "sparse"` returns true, any other mode returns
false). For every other provider `vector_mode` is ignored, as the operator ignores it. Otherwise the builder checks boolean
`add_sparse_vector` on the node, then in `provider_config`, defaulting to false. The value is a boolean derived from three non-secret settings, so it adds no secret exposure.

Everything is read with `.get()` and type-checked, so malformed node configs degrade to null fields.

**Embedding dimension.** Read from the stored table via the shared `detect_vector_dimension` helper in
`docpipe.utils.operators.vectordb_utils`. This helper handles flat float vectors (`len(value)`), nested chunked float
vectors (`len(value[0])`), binary quantized embeddings (`bytes` or `list[bytes]`, where dimension in bits is `len(bytes) * 8`),
and memmap-backed vector files (`read_embedding_metadata`). If the column is absent or all null, the dimension is null.
When the embeddings node config specifies `quantization: "binary" | "ubinary"` or table rows hold raw bytes, `type` is
recorded as `"binary"`; otherwise `"dense"`. The model is never loaded and no provider is called.

**Language.** If any ancestor is `lang_detect` and the table has `lang_name`, take the most frequent value that is not
`UNKNOWN`. Counting uses `pyarrow.compute.value_counts` on the column, so it does not materialise Python rows.

**ACL propagation.** A run's value is true if *any* node of the flow definition is an `acl_operator` (ancestor,
descendant, or sibling), otherwise false. Looking at the whole definition is deliberately conservative, because a consumer
uses the flag to decide whether it may serve rows without per-document access control. The merge into the card (D4)
is: true replaces null and false, false replaces null, and true is never lowered. The value stays null until a run is recorded from a flow
definition with usable nodes, or a curator sets it (a run with no definition, or one with no usable nodes, leaves it null), so a consumer can treat null as "unknown" instead of "not protected". A failed first recording
(D9) leaves null, not false. A curator can set the value explicitly through `PATCH`; the next recorded run can raise it
to true but never lowers it.

### D6. Secret exclusion by allowlist

The builder never copies a config dict. It reads named location keys and nothing else.

**Why not reuse `core/lineage/dataset_naming.py`.** Its helpers are private and return lineage-style
`(namespace, name)` pairs (for example `s3://docs` and `incoming`), not the `name` and `paths` the card needs. It also
resolves `${VAR}` placeholders, which the card must not do. The builder therefore has its own closed table and copies
only the *stripping rules* that dataset_naming applies: drop the query and fragment, never keep user info, keep scheme,
host, port and path of a URL.

| Provider | `name` | `paths` |
|---|---|---|
| `filesystem`, `local`, `file` | first of `paths` | `paths` |
| `s3`, `ibm_cos` | `bucket` | `[prefix]` |
| `sharepoint`, `onedrive`, `dropbox` | `drive_id` or `document_library_id` when present | `[folder_path]` or `[file_path]` |
| `google_drive` | `drive_id` when present | `[folder_path]`, `[folder_id]` or `[file_id]` |
| `box`, `box_driver` | none | `[folder_id]` or `[file_id]` |
| `web` | host of the first URL | each URL reduced to scheme, host, port, path |
| `slack` | none | `channel_names` or `channel_ids` when present |

Rules that apply to every row:

- A value for which `is_vault_reference()` is true is skipped, so the card does not reveal that a field was a vault
  reference or what it pointed at. The flow definition in the operator config still holds other nodes' references as
  written (see Context), so the skip rule works. It is not a defence on its own: it is one layer next to the allowlist.
- A `${VAR}` placeholder is recorded as written. The builder does not resolve environment variables, so a resolved secret
  can never enter the card.
- An unknown provider yields `input: provider` with no `name` and no `paths`. This is deliberately conservative:
  supporting a provider is a one-line table edit plus a test.

Two tests guard the "no secrets" requirement. A builder-level test feeds nodes seeded with sentinel secrets under every
credential key the repository knows, serializes the card to JSON, and asserts none of the sentinels appear. A second
test goes through the real `PythonOperatorExecutor` with a registered fake provider, puts a `vault://` reference in a
location field of an upstream node, builds the operator, runs the builder on the operator's own config, and asserts that
neither the reference nor the canary value is in the card. The second test pins the behaviour that makes the skip rule
work, so a future change to reference resolution cannot silently break it.

### D7. Idempotency, retention, ordering

- **Run identity.** `run.id = job_run_id`. Micro-batches in one run share the job run ID, so each re-recording replaces
  the same entry.
- **`executed_at`.** The first recording sets it from `JobStats.start_time` (epoch seconds, converted to UTC RFC 3339).
  If stats are unavailable, the recording time is used. A replacement copies the existing `executed_at`.
- **`duration`.** Whole seconds from `executed_at` to now, refreshed on each re-recording, so the last micro-batch leaves the
  final value.
- **Documents.** `input_count` is the rows the `document_set` node received and `processed_count` the rows it stored
  (the `processed_docs` value the operator already reports), from this recording's own table. They are not read from
  `JobStats`: `completed_docs` is written only by `determine_and_update_final_documents_count`, after the whole flow
  ends, so reading it while the node runs always yields 0, and `total_docs` counts ingested files, which can differ from
  the rows this node sees. A recording that replaces an existing run (a further micro-batch) adds its counts to the job's
  `documents`. A recording that appends a new run sets them, so the job shows the latest run only. Batches with a failed
  store are not recorded and so are not counted. A retried batch that had already been recorded counts twice; this is
  accepted, since the counts describe volume, not identity, and the run's retry is rare.
- **Operators.** Replaced on each re-recording of the run. Micro-batches share one flow definition, so the content is
  identical.
- **Retention.** After the merge, collect `(executed_at, flow, job, run)` for the flow entry, sort ascending, and drop the
  oldest until at most 50 remain, then delete jobs with no runs. 50 is a module constant (`MAX_RUNS_PER_FLOW`) and is not
  configurable in this change. Runs with unparsable `executed_at` sort as oldest, so bad data cannot pin the list.

### D8. Concurrency: per-document-set lock

A module-level registry (`document_set_locks.py` in the document sets application layer) maps `document_set_id` to a
`threading.RLock`, guarded by a small registry lock. `record_run`, `raise_acl_flag` and `update_descriptive_fields` hold the document set's
lock across read-modify-write. This covers the Python orchestrator's thread pool and a concurrent REST PATCH against a
running flow in the same process.

**The lock must also guard the existing writers.** `DocumentSetService.update_document_set` and
`_compute_and_update_metrics_with_ref` (called by `store_data`) read the whole `DocumentSet` and write it back. Without
the lock, a micro-batch could read the set, a second micro-batch could record its card entry, and the first write would
then store the stale copy without that entry. Both methods therefore take the same per-set lock around their
read-modify-write. Their behaviour and signatures are otherwise unchanged. The lock is re-entrant, and `store_data` never
holds it across the data write itself, only across the metadata read-modify-write.

**The lock registry does not grow without bound.** It is a `WeakValueDictionary`, so an entry disappears once no thread
holds or waits on that document set's lock. A thread keeps its lock alive for as long as it uses it, so mutual exclusion
is never broken by an eviction.

**Cross-process writers (Prefect process workers, multiple API replicas) are not serialized.** For Postgres-backed
deployments two processes can interleave a read-modify-write and lose one change. What is lost depends on the writer:

- **A run entry heals.** A run is re-recorded on every micro-batch, so a lost entry is written again by the next batch of
  the same run. A job with a single batch has no later batch, so even this is not guaranteed there.
- **A `PATCH` edit does not heal.** A worker in another process can write a stale card over a `PATCH`, and nothing
  writes the edit again. This includes a `PATCH` that set `propagate_source_acls` to true.
- **A raise of `propagate_source_acls` does not heal.** The raise (D9) happens once, before the rows are written. A stale
  write from another process can put the flag back to its old value, and nothing writes it again.

The loss window is the milliseconds between a read and a write. The raise in D9 is also under the per-set lock, so it
cannot lose to a writer in the same process. A real fix needs a row-level lock or an optimistic version column on the
asset repository port, which is a separate change. It is tracked as a follow-up and as a gap for the ACL flag in
particular: until it lands, a multi-replica or process-worker deployment can lose a raised flag. The guide states
which cases are affected.

### D9. Operator integration and failure isolation

`DocumentSetOperator.transform()` touches the card in two steps with different failure rules.

**Step 1: raise the ACL flag before the rows are written (required).** Once the set has been created or found, and
when the flow definition contains an `acl_operator` (`DataCardRunBuilder.flow_has_acl_operator(*, config)`), call
`DataCardService.raise_acl_flag(*, document_set_id)` before `service.store_data(...)`. It takes the per-set lock and sets `propagate_source_acls` to true, creating the card if the
set has none. It is not wrapped in the best-effort handler. Any exception propagates, the node fails, and the rows are
not written. This keeps the flag from being `false` while protected rows are visible: retrieval and SQL read the flag and
serve a set with no filter when it is `false`. The raise is not limited to the update-by-ID path, because
`create_document_set` can return an existing set found by name. A flow without an `acl_operator`, or without a
definition, does not raise. A set whose first recording fails and whose flow has no `acl_operator` keeps a null flag,
which counts as protected.

**Step 2: record the run after the rows are written (best effort).** After `service.store_data(...)` succeeds on both the
create and the update-by-ID paths, call a private helper `_record_data_card(*, table, document_set_id, metadata)`:

```python
try:
    record = DataCardRunBuilder.build(config=self.config, table=table, start_time=self._read_job_start_time())
    DataCardService(repository=metadata_repository).record_run(document_set_id=document_set_id, run=record)
    metadata[META_DATA_CARD_STATUS] = "recorded"
except Exception as exc:  # noqa: BLE001 - card is best effort, must never fail the node
    logger.warning("Data card recording failed for document set %s: %s", document_set_id, type(exc).__name__)
    metadata[META_DATA_CARD_STATUS] = "failed"
    metadata[META_DATA_CARD_ERROR] = type(exc).__name__
```

- The helper is not reached for empty tables, a missing `id` column, or a failed store, because those paths return or
  raise earlier.
- Step 2 can still derive and merge the flag. The raise in step 1 is why a failure of step 2 cannot leave the flag lower
  than the flow requires.
- Only the exception class name goes to metadata and the log, so no message text, which could contain paths or values,
  is propagated.
- The operator passes the metadata repository it already built for `DocumentSetService`, so no second connection is
  opened.
- `_read_job_start_time()` calls `JobStatsService.get_job_run_stats(job_run_id=...)` and returns only `start_time`, or
  `None` on any exception or when `job_run_id` is empty.
- The returned table is the untouched input table. The existing metadata keys are unchanged. Two keys are added in
  `OperatorConstants.DocumentSet`: `META_DATA_CARD_STATUS` and `META_DATA_CARD_ERROR` (values `data_card_status`,
  `data_card_error`). The unused `OperatorConstants.Metadata.META_DATA_CARD` stays untouched.

### D10. REST layer

- **DTOs** (`api/dto/data_card_dto.py`): `DataCardResponse` (all fields, nested response models),
  `DataCardUpdateRequest` with `model_config = ConfigDict(extra="forbid")` so `flows` and unknown fields fail
  validation. The global validation handler maps that to 400, matching the rest of the API. Limits reuse
  `DESCRIPTION_MAX_LENGTH` and `DESCRIPTION_PATTERN` from `field_definitions.py`, with new constants for `language` (64)
  and curator fields (256).
- **Mapper:** `DataCardMapper.to_response(*, card, flow_names)` maps the domain card to the DTO. Routes never return
  domain objects.
- **Routes** in `api/routes/document_sets.py`: `GET` and `PATCH /{document_set_id}/data-card`, using the existing
  `DocumentSetIdPath`, `DocumentSetServiceDep`, and a new `DataCardServiceDep` provided by `api/dependencies.py`
  (built from the same cached repository).
- **Roles** (`backend/authorization`): `GET` needs no guard, because a viewer may call every `GET` under `/api/v1/`.
  `PATCH` carries `require_role(Role.EDITOR)` like the other document set write routes. `PATCH` is how a curator
  declares that a set written before this change is unprotected (`propagate_source_acls` false), so this guard is the
  access control for that decision, and it can only declare a set unprotected while its flag is null or false. Every `PATCH` that reaches the service call is audited by the service decorator (D4), as
  `backend/authorization` requires for writes under `/api/v1/`. A request that FastAPI rejects first (an unknown field, a null
  `propagate_source_acls`, an over-long value) or that `require_role` refuses (403) never reaches the decorator, so it is
  rejected by the API without a `document_set.data_card.update` entry. The audit log therefore records the updates that were
  attempted against a document set, which is what a reviewer needs, and not every malformed request. The route takes the caller through
  `Depends(get_actor_context)` and passes it as `actor`, as the project routes do.
- **Readers see storage paths.** The card's `sources` and `derivative_store` hold provider names, bucket or index names,
  URL hosts and filesystem paths (never credentials, D6). Any authenticated viewer can read them through `GET`. This is an
  accepted trade-off: a viewer already reads the flow definitions through `GET /api/v1/flows`, which carry the same
  values, so the card exposes nothing new. A deployment that wants to hide them needs flow-level read control, which the
  platform does not have.
- **404 for an unknown set:** neither route pre-checks. `GET` calls `DataCardService.get_card`, and `PATCH` calls the audited
  `update_descriptive_fields`, which would otherwise be skipped and leave the 404 out of the audit log. `DataCardService`
  raises the same 404 `DocpipeException` as `DocumentSetService` (D4), so the response is identical to existing routes.
- **Flow name refresh.** For `GET` and `PATCH`, the route collects the distinct flow IDs in the card and calls the flow service
  `get_flow(flow_id)` once per ID, catching any exception to fall back to the recorded name. Lookups hit the local flow
  repository, and the number of distinct flows writing to one document set is small. The refreshed names go to the
  mapper only, never back to storage.
- **Field handling on PATCH.** Omitting a field leaves it unchanged. An explicit `null` clears a descriptive field, so a
  wrong summary can be removed. `propagate_source_acls` is a strict boolean in the DTO, with no null accepted, so null, `1`, `0` and `"true"` are a 400. Its
  request schema carries no `default`, because an omitted key never reaches the service.
  Lowering true to false is a 409 (D4).

### D11. Why the card is not in `DocumentSetResponse`

The card can be large and is only needed on a detail page. Keeping `DocumentSetResponse` unchanged avoids growing every
list response and keeps the existing contract byte-for-byte. A consumer that wants the card calls the dedicated route.

## Alternatives Considered

| Alternative | Why not |
|---|---|
| Separate `document_set_data_cards` table | Requires new migrations on three adapters and a join. The card already persists through the asset serialization. |
| Store the card inside `metadata` | `metadata` is user-owned and replaced by `PATCH`, so a user update would erase provenance. |
| Keep the flat `DataCard` and add fields | Cannot represent several flows or a run history. It is unused, so replacing it costs nothing. |
| Record from the orchestrator instead of the operator | Puts operator-specific knowledge in the orchestrator and records even when no document set exists. Violates "business logic in transform, orchestration in orchestrator". |
| Add `SessionInfo.flow_name` | Needs orchestrator and Prefect batch subflow changes for a name that the flow definition already carries and that `GET` refreshes by flow ID anyway. |
| Record `entity_store` nodes | No consumer exists yet. The model is lenient, so adding them later is additive. |
| Denylist of secret keys | Fails open when a new credential key appears. The allowlist fails closed. |
| Opt-out parameter on `document_set` | Adds an operator parameter and properties-panel work for a metadata-only record. Deferred. |
| Unbounded run history | Grows the asset row on every scheduled run. |

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| Lost update when two processes write the same card (Postgres, multi-replica, process workers) | Documented limitation. Per-run replacement heals a lost run entry on the next micro-batch of the same run, but not in a single-batch job. It does not heal a lost `PATCH` edit or a lost raise of `propagate_source_acls`. A repository-level lock or version column is a separate change, tracked as a gap for the ACL flag (D8). |
| A failed card write leaves `propagate_source_acls` false while protected rows are visible | The raise of the flag happens before the rows are written and is required: if it fails, the node fails and nothing is written (D9). |
| Stale write by `store_data` or `update_document_set` erasing a concurrently recorded run (same process) | Both take the same per-set lock as `record_run` (D8), with a test that races them. |
| Card growth | 50-run retention per flow. Only allowlisted fields are stored. |
| Lock registry grows with the number of sets | The registry holds weak references, so an unused lock is dropped (D8). |
| `language` is fixed by the first detecting batch | Intended. A curator changes it by `PATCH`. |
| A viewer reads source and store locations from the card | Accepted. The same values are in the flow definitions a viewer can already read (D10). |
| Enterprise schema drift | A hand-written enterprise-shaped fixture pins the documented fields, and the round-trip test fails if either side renames a field. |
| Secret leakage through a new provider key | Allowlist table plus the sentinel-secret test. Unknown providers record nothing but the provider name. |
| A change to secret resolution starts resolving the flow definition in operator configs | The executor-path secret test (D6) fails first. |
| An editor lowers `propagate_source_acls` to expose a protected set | `PATCH` refuses true to false (409) and refuses null (400). Declaring a legacy set unprotected stays possible while the flag is null or false (D4, D10). |
| Consumer reads an unrecorded card as "no ACL" | `propagate_source_acls` is true, false, or null, and null means no run with a usable flow definition has been recorded (D5). The merge never lowers true. |
| Derivative sink on a sibling branch is not in the card | Accepted gap. Only ancestors and downstream `vectordb` nodes are listed (D5). |
| Downstream sink listed before it has run | The card records the flow as declared. A consumer must treat an unreachable store as unavailable. |
| `connection` label typo points a consumer at nothing | The consumer reports the store as unroutable and never falls back to the default connection. |
| Micro-batch duplicates | Run ID as the identity, with a test of three sequential and N concurrent recordings. |
| Slow card write delaying the pipeline | One read, one write per `document_set` node execution, and the work is bounded by retention. A start time lookup failure returns `None` immediately. |
| `updated_at` churn on the set | Accepted. The set is already updated on each store. |
| Embedding dimension read on a huge table | Reads one element of one column. No materialisation. |
| Flow renamed or deleted after a run | The card keys by ID. Names are refreshed on read and fall back to the recorded name. |
| Breaking removal of flat `DataCard` | Unused in `src/`, and referenced only by tests and a legacy repository import. Both are updated in the same change. |

## Migration Plan

None. No flat `DataCard` has ever been written, so no stored data needs conversion. A stored flat card, if one exists
somewhere, loads as an empty card (D1). Rollback is a revert. The old flat `from_dict` reads its keys with defaults, so a
stored nested card loads as an empty flat card and nothing fails. Provenance recorded since the change is then invisible
but not corrupt, and it reappears if the change is restored.

Document sets written before this change have no card, so `propagate_source_acls` is null for them. Consumers treat
that as unknown and protected. A curator opens such a set with `PATCH .../data-card`.

## Open Questions

None blocking. Deferred on purpose and recorded as non-goals: an opt-out parameter, the derivatives view, entity store
recording, and cross-process locking. The version column that would close the cross-process gap is a follow-up, and the
ACL flag is the case that matters most for it (D8).
