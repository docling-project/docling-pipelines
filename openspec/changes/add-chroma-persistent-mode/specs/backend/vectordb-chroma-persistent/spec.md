# backend/vectordb-chroma-persistent Specification

## Purpose
Defines the persistent mode of the Chroma provider, in which Chroma runs inside the pipeline process and stores its data in a local directory. Collection lifecycle, record mapping, batching, failure isolation and stale-chunk cleanup, and the rejection of stored embedding functions, are the same as in `backend/vectordb-chroma`.

## ADDED Requirements

### Requirement: Persistent mode configuration
The Chroma provider SHALL accept `connection_type: "persistent"` with a required `persist_directory`. Host, port, TLS, authentication and timeout fields SHALL be ignored in this mode, and `DOCPIPE_CHROMA_MAX_CONNECTIONS` SHALL NOT apply. `index_parameters` SHALL be supported.

#### Scenario: Minimal configuration
- **WHEN** `provider_config` holds `connection_type: "persistent"`, `persist_directory: "demo"` and a `collection_name`
- **THEN** the configuration is valid and no network connection is opened

#### Scenario: Server fields are ignored
- **WHEN** a persistent configuration also sets a remote `host`, `secure: false`, `auth_type: "token"` and no `api_key`
- **THEN** the configuration is valid

#### Scenario: Missing directory
- **WHEN** `connection_type` is `persistent` and `persist_directory` is absent or blank
- **THEN** validation fails with an error that names `persist_directory`

### Requirement: Persistent mode dependency
Persistent mode SHALL need the `chroma-persistent` extra. When only the HTTP client package is installed, the adapter SHALL fail with status 400 and a message that names the extra. Server and Cloud modes SHALL work with either package.

#### Scenario: Only the HTTP client is installed
- **WHEN** a persistent flow runs in an environment with `chromadb-client` only
- **THEN** it fails before anything is written, with a message that names `chroma-persistent`

#### Scenario: Server mode with the full package
- **WHEN** a flow with `connection_type: "server"` runs with the full `chromadb` package installed
- **THEN** it works as with the HTTP client package

### Requirement: Directory confinement
`persist_directory` SHALL resolve to a directory below the root set by `DOCPIPE_CHROMA_PERSIST_ROOT`, which defaults to `chroma` in the docpipe data directory. The root itself SHALL be rejected. A relative path SHALL be resolved against that root. A path that leaves the root, directly or through a symbolic link, SHALL be rejected with status 400 before any directory is created. The error MUST NOT reveal the location of the root.

#### Scenario: Relative directory
- **WHEN** `persist_directory` is `demo`
- **THEN** data is stored in `demo` under the root, and the directory is created when missing

#### Scenario: Path traversal
- **WHEN** `persist_directory` is `../../etc`
- **THEN** the configuration is rejected and no directory is created

#### Scenario: Absolute path outside the root
- **WHEN** `persist_directory` is `/tmp/other`, and that is not inside the root
- **THEN** the configuration is rejected and no directory is created

#### Scenario: Symbolic link that leaves the root
- **WHEN** `persist_directory` names a link inside the root that points outside it
- **THEN** the configuration is rejected

#### Scenario: The root itself
- **WHEN** `persist_directory` is `.`
- **THEN** the configuration is rejected

#### Scenario: Directory that only shares a prefix
- **WHEN** the root is `/data/chroma` and `persist_directory` is `/data/chroma-other`
- **THEN** the configuration is rejected and no directory is created

### Requirement: Root directory and permissions
The root SHALL NOT be configurable from a flow. New directories SHALL be accessible only to the user that runs the process.

#### Scenario: Different root
- **WHEN** `DOCPIPE_CHROMA_PERSIST_ROOT` is `/srv/chroma` and `persist_directory` is `demo`
- **THEN** data is stored in `/srv/chroma/demo`

#### Scenario: New directory
- **WHEN** a run creates `demo`
- **THEN** other users of the machine cannot read it

### Requirement: Shared embedded client
Concurrent micro-batches in one process SHALL be able to use the same directory. Opening and closing embedded clients SHALL be serialized within the process. Closing one adapter MUST NOT interrupt another that uses the same directory.

#### Scenario: Concurrent micro-batches
- **WHEN** 10 micro-batches open the same directory at the same time
- **THEN** all of them connect, and their opens do not overlap

#### Scenario: One adapter closes first
- **WHEN** one of two adapters on the same directory closes
- **THEN** the other can still write

#### Scenario: Two spellings of one directory
- **WHEN** one flow uses `demo` and another uses `./demo`
- **THEN** both use the same store

#### Scenario: Enrichment during a run
- **WHEN** enrichment reads a directory while a flow writes to it
- **THEN** both succeed

### Requirement: Persistent mode limits
Documentation SHALL state that one directory must be used by one process at a time, that a Chroma server is needed for distributed runs and production, and that every flow author can read and change every directory below the root. Every persistent run SHALL log a warning that says so.

#### Scenario: Warning on validation
- **WHEN** a flow with `connection_type: "persistent"` is validated
- **THEN** a warning states that the mode is for local, single-process use

#### Scenario: Warning on a run
- **WHEN** a flow with `connection_type: "persistent"` runs
- **THEN** the log contains the same warning

### Requirement: Persistent mode enrichment and lineage
Enrichment SHALL NOT create a directory: when `persist_directory` does not exist it SHALL return no resources and report the new collection as usable. Lineage SHALL name the dataset with the namespace `chroma://persistent/{path}`, where the path is the resolved directory relative to the root.

#### Scenario: Enrichment before the first run
- **WHEN** enrichment runs for a directory that does not exist
- **THEN** `available_resources` is empty, no directory is created, and flow enrichment succeeds

#### Scenario: Persistent dataset name
- **WHEN** a flow writes to collection `docs` with `persist_directory` set to `demo` or `./demo`
- **THEN** the dataset namespace is `chroma://persistent/demo` and the name is `default_tenant.default_database.docs`
