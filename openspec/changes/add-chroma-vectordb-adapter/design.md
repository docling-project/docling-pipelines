# Design

## Context

`VectorDBOperator` builds one adapter per node per micro-batch, and by default up to 10 micro-batches run at once in threads. Each adapter connects, looks up stale chunks, writes and closes. The operator hands the adapter every chunk of the micro-batch in one call.

Chroma facts come from the 1.5.9 source and docs. Those marked **(tested)** were confirmed against a local 1.5.9 server with the Chroma client. Chroma Cloud is untested.

## Goals / Non-Goals

**Goals**
- Chroma server and Chroma Cloud through the existing port, with no change to the port or the operator's write path.
- Few round trips, bounded adapter memory, bounded waiting, and a bounded load on the server.

**Non-Goals**
- See the proposal. Persistent mode has its own change.

## Components

Everything new is in the outbound adapter layer. The operator depends on `VectorStorePort` only.

```mermaid
graph TD
    OP[VectorDBOperator] --> PORT[VectorStorePort]
    PORT -.implemented by.-> AD[adapter.py<br/>ChromaAdapter]
    MF[VectorDBMetadataFetcher] --> RM[resource_metadata.py]
    AD --> CFG[config.py]
    AD --> IM[index_manager.py]
    AD --> BP[batch_processor.py]
    AD --> PO[client_pool.py]
    RM --> PO
    IM --> PO
    BP --> PO
    PO --> CL[client.py]
    CL --> SDK[chromadb-client]
```

| File | Responsibility |
|---|---|
| `__init__.py` | Exports nothing, so that `config.py` can be imported without `chromadb` |
| `config.py` | Fields, mapping and unsupported-input checks. Never imports `chromadb` |
| `constants.py` | Limits, reserved keys, defaults |
| `client.py` | Settings, connect, timeouts, close, error classification, redaction |
| `client_pool.py` | Share clients, limit concurrent requests |
| `index_manager.py` | Get, create and validate the collection |
| `batch_processor.py` | Records, batches, writes, isolation, lookup, delete |
| `resource_metadata.py` | Flow enrichment |
| `adapter.py` | `ChromaAdapter(VectorStorePort)` |

## Decisions

### D1. `chromadb-client`, not `chromadb`

`chromadb-client` is the HTTP-only package: small, pure Python, and with no advisories listed on PyPI. The full `chromadb` package has four open advisories with no fixed version. Both install the `chromadb` import package, so only one can be present.

### D2. Chroma-specific chunk key

`generate_positional_pk` yields at least 136 bytes, over Chroma Cloud's 128-byte limit. The adapter uses `sha256(identity)`, which gives about 72 bytes. The key stays positional, so a write is an idempotent upsert and safe to retry. The shared helper is unchanged, because changing it would orphan data stored by other providers.

### D3. Grouped lookup through a metadata key

Chroma's `get` has no ID prefix filter. Every record carries `docpipe_file_key`, and the lookup sends `{"docpipe_file_key": {"$in": [...]}}` for up to 100 documents at a time, requesting IDs only, in pages of 1,000 (300 on Cloud). The key is also the ID prefix, so most IDs need no metadata. IDs without the chunk format (rows stored without chunks) get one follow-up request.

- *Tested*: one grouped lookup of 100 documents took about 30 ms, against 114 ms for 100 lookups on a local server.
- *Alternative*: one request per document, as in Milvus and Weaviate. Rejected: 100 round trips per micro-batch.

### D4. Connecting without a helper thread

The SDK creates its HTTP session with no timeout and sends several requests inside its constructor, so a stalled server blocks it for good **(tested)**. A thread with a deadline would leave a blocked thread behind for each attempt.

`client.py` instead subclasses the SDK's `Client` and overrides two methods that the constructor calls just before its requests. Each sets a timeout on the session first.

```mermaid
sequenceDiagram
    participant P as client_pool
    participant C as Client subclass
    participant S as Chroma
    P->>C: connect(settings, timeout)
    C->>C: get_user_identity: bound the session
    C->>S: GET identity
    C->>C: _validate_tenant_database: bound the admin session with the time left
    C->>S: GET tenant, GET database
    alt All answered
        C->>C: Set timeout for normal requests
        C-->>P: Ready
    else Timeout or refused
        C->>C: Close both sessions
        C-->>P: 503 naming host and port
    end
```

- **Tested**: stalls at the first, second and third request each failed after the timeout, with no client left in the SDK.
- **Closing**: the SDK's `close()` leaves the HTTP sessions open **(tested)** and keeps one internal registry entry per client **(tested)**, also when connecting fails after the first request. `client.py` closes both sessions and removes the entries itself.
- **Private names**: this uses `_server`, `_session`, `_admin_client`, `_validate_tenant_database` and the system registry. The exact version pin and a contract test on the real package guard them, and connecting fails if one is missing.
- `index_manager.py` also reads `_model.dimension` and `_model.serialized_schema` of a collection, for the dimension check and D11. If one is missing, opening the collection or checking its dimension fails with status 400, so neither check is skipped silently.
- *Alternative*: a deadline thread. Rejected: threads and sockets leak on every stalled attempt.

### D5. Settings isolation

The SDK's `Settings` reads `.env` and also `CHROMA_*` environment variables. `_env_file=None` stops only the first: variables can still add an authentication provider or headers, and turn off certificate checks **(tested)**. Passing explicit values is not enough either, because dictionaries such as the headers are merged with the environment **(tested)**.

- A subclass of `Settings` accepts constructor arguments as its only source. A contract test sets a variable for every field and asserts that nothing changes.
- `chromadb.CloudClient` is not used, because it reads `CHROMA_TENANT` and `CHROMA_DATABASE` directly.
- The server address is passed as a full URL. The SDK drops the port of a bare host name that starts with `http` **(tested)**.
- Proxy variables such as `HTTPS_PROXY` still apply, as the SDK offers no switch. The docs say so.

### D6. Shared connection pool

One SDK client wraps one pooled HTTP session, so threads can share it. Ten threads wrote and read 5,000 records through one client without mixed-up results **(tested)**.

```mermaid
stateDiagram-v2
    [*] --> Connecting: first acquire
    Connecting --> Ready: connected
    Connecting --> [*]: failed, all waiters get the error
    Ready --> Ready: acquire or release, others remain
    Ready --> Idle: last release
    Idle --> Ready: acquire within 60 s
    Idle --> [*]: 60 s passed, client closed
    Ready --> Retired: 401 or 403
    Retired --> [*]: last release, client closed
```

| Topic | Decision |
|---|---|
| Client key | Host in lower case, port, TLS, tenant, database, authentication type and header, credential digest, timeout |
| Credential digest | HMAC-SHA256 with a random key per process, as the secrets guide asks for caches. Never logged |
| Limiter key | Host, port, TLS and credential digest. Clients that differ only in tenant, database or timeout share one limit |
| Limiter | A bounded semaphore around each SDK call, released only by the caller that took it. No caller takes a second slot, so waiting cannot deadlock |
| Connecting | Takes one slot, which is returned when connecting ends |
| Locking | One lock protects the registry. It is never held during a network call, while closing a client, or while waiting for a slot |
| Idle close | A daemon timer. Under the lock it checks that the entry is still registered, unused and in the same idle period, then removes it and closes it after releasing the lock |
| Retirement | On HTTP status 401 or 403, read from the exception chain as in D8. The entry leaves the registry at once and closes on its last release |
| Exit | `atexit` closes every client without waiting. Requests still running fail |
| Fork | `os.register_at_fork` gives the child a new lock and an empty registry. It neither takes the old lock nor closes inherited clients |
| HTTP limit | `chroma_http_max_connections` is set to the same value |
| Setting | Read when a limiter is created, so a change needs a restart |

The default of 10 matches Chroma Cloud's limit of 10 concurrent reads and 10 concurrent writes per collection. The limit is an environment variable, because flows share the pool and no flow may change it for the others.

- *Alternative*: one client per adapter, as the other providers do. Rejected: several flows in one process could together exceed the Cloud limits. The gain in speed is small, and it is not the reason for the pool.

### D7. One writer per adapter

Ten concurrent micro-batches already fill the pool's 10 slots. Users tune concurrency with `max_concurrent_batches`.

### D8. Writing

```mermaid
flowchart TD
    A[Next batch] --> B[Check vectors locally]
    B --> D[Upsert]
    D --> R{Result}
    R -- Success --> A
    R -- Temporary --> RT{Attempts left?}
    RT -- Yes --> W[Free the slot, wait] --> D
    RT -- No --> STOP[Stop, fail the remaining records]
    R -- Rejected --> ONE{One record?}
    ONE -- No --> SPLIT[Split in half] --> D
    ONE -- Yes --> F1[Fail it] --> LIM{100 in a row?}
    LIM -- Yes --> STOP
    LIM -- No --> A
    R -- Persistent --> STOP
    R -- Other --> FB[Fail this batch] --> A
```

| Class | Examples | Action |
|---|---|---|
| Temporary | transport errors, 429, 502, 503, 504 | Retry the same batch, then stop |
| Rejected | 400, 413, 422, client-side validation errors | Split the batch |
| Persistent | 401, 403, 404 | Stop |
| Other | 500 and anything unknown | Fail this batch and continue |

- **Longest wait**: a request to a server that stops answering takes about `3 * timeout` plus at most 2.25 seconds of delays, so about 3 minutes with the default `timeout` of 60 and 15 minutes with the maximum of 300. A write then stops and sends no further batches. Time spent waiting for a slot comes on top (D6). During a delay the writer holds no slot, but it keeps its worker thread, its micro-batch in memory and its lease on the shared client.
- Errors are classified by exception type and HTTP status in the exception chain, never by message text. A 413 arrives as a plain `Exception`, so its status is read from the HTTP error underneath.
- One bad record rejects its whole batch **(tested)**. Splitting isolates one record in 200 with about 16 extra requests.
- The default batch size is 500. Chroma recommends 50 to 250 records, but parallel writers with small batches were slower on a local 1.5.9 server, also with the bare client **(tested)**: for 50,000 chunks of 768 dimensions, 4 writers reached 230 chunks/s with 200 and 967 with 500; 10 writers reached 657 and 859. Size is estimated arithmetically: the UTF-8 length of text, ID and metadata values, plus `4 * dimension * 4/3` bytes for the base64 vector.
- The SDK rejects a batch with a repeated ID **(tested)**. Duplicates are removed across the whole write before batching: the last one is sent, and all count as indexed.
- Chroma Cloud size quotas are not enforced locally, because customers can have them raised.
- The server reports its version as `1.0.0`, so no behaviour depends on the version number.
- The server's maximum batch size can be missing, which the SDK reports as `-1`. That means no server limit.

### D9. Deletion failures raise

The operator logs a failed-deletion count for stale chunks but ignores it for soft-deleted documents. A returned count would therefore leave the chunks of a deleted document searchable while the run succeeds. The Chroma adapter raises instead. For stale chunks the operator logs the message and continues; for soft-deleted documents it rolls back and fails, as `backend/vectordb-operator` requires.

- *Alternative*: fix the operator. It is the better place, but it changes every provider, so it belongs in its own change.

### D10. Text without a mapping

Default mappings leave out `content` for dense nodes. Vectors without text would be useless for retrieval, so the text is always written to Chroma's document field. An omitted document keeps the old text on upsert, so an empty string is sent to clear it.

### D11. Stored embedding functions

A Chroma collection can carry the settings of an embedding function. docpipe supplies its own vectors and never needs it, so stored settings are treated as untrusted data.

- Every collection handle is checked before it is used, from `configuration_json` and the serialized schema, which are plain JSON. Any stored function whose type is not `legacy` or `unknown` is rejected. Those two are what Chroma stores when there is none **(tested)**.
- The adapter never reads `collection.configuration` or `collection.schema`. The metric and dimension also come from the raw settings. A collection whose metric is missing there is rejected, because writing with the wrong metric gives wrong search results without an error. A 1.5.9 server reported it for every kind of collection tried, including those created with legacy metadata or a schema **(tested)**.
- A contract test on the real package asserts that such a collection is rejected and nothing is built.

### D12. Checks that need no connection

The operator does not build the adapter when a flow is validated with an unresolved secret reference, but it does validate `provider_config` against the config class. That dictionary already holds the feature mappings, the available features and the sparse flag. Mapping and unsupported-input errors are therefore raised by `ChromaConfig`, so they are reported in that case too, and before the soft-delete cleanup of a run. Warnings need the adapter and are not shown while a reference is unresolved.

### D13. Secret destinations

`ChromaConfig.SECRET_FIELDS` holds `api_key` and `host`. The secret resolver checks a literal host against `allowed_destinations` only when the provider declares that field, so without `host` a flow could send a stored key to any server.

### D14. Spec overlap with other providers

Chroma's behaviour is in its own capability. The one shared requirement modified here, `Input table contract`, is not modified by the open Pinecone, SingleStore or Db2 changes, so the changes can be archived in any order.

## Risks / Trade-offs

- **Private SDK names (D4)** → exact pin, a contract test on the real package, and a hard failure if one is missing. An upgrade needs a review of `client.py` and `index_manager.py`.
- **Contract tests with a server do not run in CI** → they are opt-in, and their results are added to the pull requests. CI installs the package and runs the ones that need no server.
- **Pool shared by all flows (D6)** → one slow flow can hold slots that another needs. Each attempt is bounded by its timeout, which is at most 300 seconds, and frees its slot before a retry (D8).
- **`allowed_users` is dropped with a warning** → same as Weaviate. The docs say that Chroma does not filter by user.
- **A chunk with empty text gets the text of its whole document** → existing operator behaviour for every provider. Fixed separately.
- **Unmapped columns keep old values** → the docs say that removing them needs a new collection.
- **Two Cloud accounts without a tenant get the same lineage name** → set `tenant` to tell them apart.
- **Several processes** → each has its own pool, so distributed runs can exceed 10 in total. The docs say to lower the limit.
- **Stale cleanup runs before the write** → existing operator behaviour: a failed write can leave a document with fewer chunks until the next run.
- **Grouped lookup needs `docpipe_file_key`** → records written by other tools are never cleaned up. This is intended.
- **Chroma Cloud is untested** → the docs say so unless an account is available for task 7.5.

## Migration Plan

Additive. Existing flows and collections are unaffected. Rollback is reverting pull request 3, which removes the registration, docs and sample flow. Pull request 2 can stay or be reverted with its lock files.

## Open Questions

- How large an `$in` list Chroma Cloud accepts. The group size of 100 is a constant, so it can be lowered.
- Whether an account for testing Chroma Cloud is available.
