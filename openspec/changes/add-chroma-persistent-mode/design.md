# Design

## Context

`add-chroma-vectordb-adapter` adds the Chroma provider with server and Cloud modes on `chromadb-client`. Persistent mode uses the same collection API but opens the store inside the process, which needs the full `chromadb` package.

Up to 10 micro-batches in one process open and close the same directory at about the same time.

## Goals / Non-Goals

**Goals**
- Local use without a server, with the same records, keys and cleanup as the other modes.
- No access to directories outside one configured root.

**Non-Goals**
- Several processes or machines on one directory.

## Opening the store

```mermaid
flowchart TD
    A[connection_type: persistent] --> B{Full chromadb installed?}
    B -- No --> E1[400 naming the chroma-persistent extra]
    B -- Yes --> C[Resolve persist_directory, including links]
    C --> D{Inside the root?}
    D -- No --> E2[400, nothing created, root not revealed]
    D -- Yes --> L[Take the process-wide lock]
    L --> O[Open or share the store]
    O --> U[Release the lock]
    U --> F{Stored embedding function?}
    F -- Yes --> E3[400, nothing written]
    F -- No --> W[Write as usual, without the lock]
```

## Decisions

### D1. Separate extra

`chroma-persistent` pins `chromadb==1.5.9`. Both packages install the `chromadb` import package, so the two extras are declared as conflicting in `[tool.uv]`. Server and Cloud users never install the flagged package. A trial resolution of both lock files succeeded with this rule and changed no existing version.

The adapter detects the HTTP-only package by its `chromadb.is_thin_client` marker module.

### D2. Directory confinement

Flows can be submitted through the REST API, so the directory in a flow is untrusted input. The path is resolved, including symbolic links, and must be inside the root. The root comes from the environment, which the operator of the service controls and the flow author does not.

- The comparison uses resolved path objects, not string prefixes. The resolved path is what the SDK receives, and it is checked again after the directory is created.
- The default root uses the docpipe data directory, like the other local stores.
- Confinement protects the rest of the disk. It does not separate flow authors from each other: they share the root, and the default ingest root contains it. Persistent mode is therefore for single-user setups, and the docs say so.
- Flow authors cannot create links below the root, so a link swapped between check and open would need local access to the server.
- *Alternative*: accept any path, as Milvus Lite does today. Rejected: a flow author could write anywhere the service can.

### D3. One lock for open and close

The SDK keeps one embedded system per path and counts its users, but it checks for and creates that system without a lock. Two threads could create it twice, or one could open while another closes the last reference. A process-wide lock in the adapter covers opening and closing. Writes are not locked.

The SDK compares paths as text and rejects a second client for the same path with different settings. The resolved path and the settings function of the server modes (D5 there) are therefore always used. Enrichment opens and closes under the same lock.

### D4. No connection pool or deadline

The pool of the server modes limits network requests and is not used here. The SDK already shares one store per path.

The server modes run the SDK constructor under a deadline. A local open has no network wait, and it cannot be interrupted safely, so persistent mode opens directly.

### D5. The advisories and embedded mode

The advisories describe requests to a running server, which this mode does not start. A local store that someone else has prepared is still untrusted data, so the rejection of stored embedding functions (D11 in `add-chroma-vectordb-adapter`) applies here too.

## Risks / Trade-offs

- **Open advisories on `chromadb`** → separate extra, documented, and a security review before merge.
- **Two processes on one directory** → documented as unsupported. It is not detected.
- **Flow authors share all stores below the root** → documented as single-user.
- **Closing and reopening the store between micro-batches** when they do not overlap → accepted. It costs local I/O only.

## Migration Plan

Additive. Removing the extra and the connection type rolls it back.

## Open Questions

- Whether security review accepts the full package while the advisories have no fix. If not, pull request 4 does not merge, issue #928 stays open for this mode, and server and Cloud support is unaffected.
