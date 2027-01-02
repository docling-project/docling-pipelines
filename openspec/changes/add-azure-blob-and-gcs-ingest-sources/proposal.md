# Proposal

## Why

`IngestSourceOperator` reads from Amazon S3 and IBM COS but not from the other two major object stores. Users whose
documents live in Azure Blob Storage or Google Cloud Storage must copy them to S3 or a filesystem first. The project
already pins `azure-storage-blob` and `google-cloud-storage` in `pyproject.toml` and `uv.lock`, but no code imports
either, so both adapters can be added with no new dependency.

## What Changes

- Add the `azure_blob` ingest provider (Azure Blob Storage container and blob prefix).
- Add the `gcs` ingest provider (Google Cloud Storage bucket and object prefix).
- Both providers follow the S3 provider's contract: metadata-only discovery, lazy binary retrieval, extension, hidden,
  empty, size and exclude-pattern filtering, `max_files`, and incremental processing through the source's last
  modified time.
- Both providers require explicit credentials in `provider_config`. Ambient identity (Google Application Default
  Credentials, Azure managed identity, `DefaultAzureCredential`) is not used.
- Register both providers for secret references, OpenLineage dataset naming and document set data card source
  locations, and add `account_url` to the credential destination field names so a secret-backed account key or SAS
  token is only sent to an allowed destination.
- Add provider READMEs, operator reference entries and unit tests.

Backend only. No REST route, DTO, Redux slice or UI change: the Properties panel renders provider forms from the
operator metadata schema, and a provider without a brand label already shows its provider key (as `dropbox` and
`slack` do).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/ingest-source-operator`: Adds the `azure_blob` and `gcs` providers, their credential modes, discovery,
  filtering, lazy retrieval and secret handling.

## Non-goals

- No Azure service principal, managed identity or `DefaultAzureCredential` support. These need `azure-identity`, which
  is not in the lockfile, and ambient identity lets any flow author read whatever the server identity can read.
- No Google Application Default Credentials fallback, for the same reason.
- No Azure Data Lake Gen2 hierarchical-namespace API (`azure-storage-file-datalake`); ADLS Gen2 accounts are read
  through the Blob endpoint.
- No ACL propagation from IAM, RBAC or blob ACLs into `DocumentACL`.
- No storage output (write) destinations for either store.
- No frontend change, `CHANGELOG.md` edit or sample flow.

## Impact

- New: `src/docpipe/core/operators/ingest/adapters/outbound/sources/azure_blob/` and `.../gcs/` (`config.py`,
  `adapter.py`, `__init__.py`, `README.md` each), and the shared `sources/object_store_common.py` (filter rules and
  base config).
- Modified: `sources/__init__.py`, `ingest_source.py` (provider set, schemas, secret fields, description text),
  `core/operators/secret_fields.py` (`account_url`), `core/constants/constants.py` and
  `core/lineage/dataset_naming.py` (lineage), `core/operators/document_sets/data_card_run_builder.py` (source
  location), `utils/infrastructure/exception_sanitizer.py` (`azure` client module).
- Docs: `docs/operators/ingest/ingest_source_readme.md`, `docs/reference/OPERATORS.md`, `docs/guides/SECRETS_GUIDE.md`.
- Dependencies: none added; `uv.lock` unchanged.
