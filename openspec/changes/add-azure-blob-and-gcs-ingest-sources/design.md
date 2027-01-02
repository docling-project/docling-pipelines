# Design

## Context

See `proposal.md` for motivation and scope. Observed constraints in the current code:

- A source is a `DocumentSourcePort` adapter registered with `@register_source_adapter`
  (`sources/factories/source_factory.py`). `sources/__init__.py` imports each adapter to trigger registration.
- `IngestSourceOperator` handles every provider in `ADAPTER_MANAGED_PROVIDERS` through
  `_process_documents_from_adapter()`: it consumes `fetch_documents()` lazily, maps each `Document` to metadata
  (`source` = `source_url`, `last_modified` = `modified_time`, then `**Document.metadata`), skips documents whose
  `(hash(source), modified_time)` was processed before, and stops after `max_files` newly processed documents.
- `Document.metadata` is serialized into the output table with `json.dumps`. Anything an adapter puts there is
  persisted, so it must be JSON-serializable and must never hold a credential.
- Binary content is fetched later by `binary_content_fetcher._fetch_from_cloud_source()`. It resolves the ingest
  node's own references, caches one adapter instance per provider and credential digest, and calls
  `fetch_binary_content(source_id=..., provider_config=...)`.
- Secret handling is declarative. Each config class carries `SECRET_FIELDS` and `json_schema_extra={"sensitive": True}`;
  `secret_fields.DESTINATION_FIELD_NAMES` lists the key names whose literal host is checked against
  `secrets.vault.allowed_destinations`; `STRUCTURED_FIELD_NAMES` already contains `service_account_json`.
- `google_drive/config.py` already models `service_account_json` and `service_account_json_path`. The GCS config
  follows the same field names and types.
- The S3 adapter's listing is lazy and synchronous inside the async generator, does not enforce `max_files` while
  listing, and returns `None` from `fetch_binary_content` on any error.
- `azure-storage-blob==12.31.1` and `google-cloud-storage==3.17.2` are pinned and locked. `azure-identity` is not.

## Goals / Non-Goals

**Goals:**
- Two adapters with the same observable behaviour as S3 for listing, filtering, lazy retrieval and incremental runs.
- Credentials reachable only through the existing secret-reference mechanism and never persisted or logged.
- One place for the filter logic shared by the two new adapters.

**Non-Goals:**
- Refactoring the S3 adapter or the existing providers onto the shared filter module.
- Per-blob concurrency, retries or timeouts beyond the SDK defaults. Listing is metadata-only, so there is no
  download work to bound.
- A storage emulator endpoint for GCS (see D3).

## Decisions

### D1. Package layout mirrors S3, with one shared module

New packages `sources/azure_blob/` and `sources/gcs/`, each with `__init__.py`, `config.py`, `adapter.py` and
`README.md`. One new shared module `sources/object_store_common.py` holds:

- `ObjectStoreSourceConfig(BaseModel)`: `prefix`, `recursive`, `file_extensions`, `exclude_patterns`,
  `max_file_size_mb`, `skip_hidden_files`, `skip_empty_files`, `max_files`, plus the extension and prefix validators
  and `get_max_file_size_bytes()`.
- `ObjectStoreFilter.should_skip(*, name, size, config)`: a `@staticmethod` implementing the S3 rules (trailing `/`,
  empty, oversized, hidden segment, extension, exclude glob against file name and full path).

`AzureBlobSourceConfig` and `GcsSourceConfig` subclass the base and add provider fields and `SECRET_FIELDS`.

Alternative: copy the S3 code twice. Rejected: it makes four copies of the same filter. The S3 adapter is left as is,
because converting it is not part of this change.

### D2. Synchronous SDKs, lazy paging, no worker pool

Both adapters use the synchronous clients (`BlobServiceClient`/`ContainerClient`, `storage.Client`/`Bucket`) and
iterate the SDK pager directly inside `fetch_documents()`, as S3 does. The pagers are lazy: one HTTP page (Azure 5000
items, GCS 1000) is read at a time, so memory stays bounded and the operator stops reading as soon as it has enough.

- No `azure.storage.blob.aio`. It adds a second client lifecycle, and `aiohttp` is only present transitively.
- No `asyncio.to_thread` or semaphore. Discovery returns `content=b""`, so there is nothing slow to parallelise.
  `max_concurrent_downloads` and `download_timeout_seconds` are therefore not config fields.
- `fetch_binary_content()` is synchronous by contract and downloads with `download_blob().readall()` (Azure) and
  `blob.download_as_bytes()` (GCS).
- SDK default retry policies are kept.

### D3. Explicit credentials only

`AzureBlobSourceConfig` has `connection_string`, `account_url`, `account_key`, `sas_token`, `container`.
A `model_validator(mode="after")` enforces exactly one mode: `connection_string`, or `account_url` + `account_key`,
or `account_url` + `sas_token`. `account_url` must be `http(s)://` with no query string and no user information, so a
SAS token cannot ride along in a field that is logged, persisted in `source_url` metadata or put in lineage.
Client construction: `BlobServiceClient.from_connection_string(...)` or `BlobServiceClient(account_url, credential=<key or sas>)`.

`GcsSourceConfig` has `service_account_json` (`dict | str`, parsed to a dict by a validator), `service_account_json_path`,
`project_id`, `bucket`. Exactly one of the two service account fields. Client construction:
`storage.Client.from_service_account_info(info, project=...)` or `from_service_account_json(path, project=...)`.
No `endpoint_url`: with service account credentials the client still requests a token from Google, so an emulator
would not work without an anonymous-credential mode that the spec excludes. Tests use mocks.

All credential fields are `Field(repr=False, json_schema_extra={"sensitive": True})`. The schema `example` uses
obvious placeholders and carries the same `# pragma: allowlist secret` annotation the S3 config uses.

Alternatives rejected: `DefaultAzureCredential` and Google Application Default Credentials. They need
`azure-identity` (not locked) and let any flow author act as the server's ambient identity. They can be added later
as an explicit opt-in field without changing these requirements.

### D4. Discovery

Azure: `container_client.list_blobs(name_starts_with=prefix, include=["metadata"])` when `recursive`, otherwise
`walk_blobs(name_starts_with=prefix, delimiter="/", include=["metadata"])` skipping `BlobPrefix` items. `metadata` is
requested only to detect `hdi_isfolder` markers.
GCS: `bucket.list_blobs(prefix=prefix, delimiter=None if recursive else "/")`.

Both build a `Document` with `content=b""`, `id` = blob name, `name` = last segment, `source_url`
`azure_blob://<account>/<container>/<blob>` (account from `service_client.account_name`) or `gs://<bucket>/<object>`,
`modified_time` from the SDK, MIME type guessed from the name (GCS prefers the object `content_type`), and metadata
limited to the fields in the spec. No endpoint, URL with a query, or credential goes into metadata. Azure and GCS
`etag` values are stored without surrounding quotes, as S3 does.

### D5. `max_files` is not applied while listing

`build_config_from_operator_params()` accepts `max_files` because the port requires it and stores it on the config,
but neither adapter stops listing at that number. The operator already stops after `max_files` newly processed
documents; capping the listing would count already-processed documents too and starve an incremental run whose
first `max_files` blobs are unchanged. This is the S3 behaviour. Dropbox and Box cap at listing time and have that
limitation.

### D6. Lazy retrieval and source identifiers

`fetch_binary_content()` parses `source_id` (`azure_blob://` or `gs://`), rejects a different account, container or
bucket than the one in `provider_config`, then downloads. A bare name is accepted and read from the configured
container or bucket, as S3 allows. Clients are cached per adapter instance under `cache_key_digest(...)` of the
credential parts, which is what `_fetch_from_cloud_source()` relies on when it reuses the adapter instance.
Any failure returns `None`.

### D7. Error handling avoids echoing request URLs

Adapters catch `azure.core.exceptions.AzureError` and `google.api_core.exceptions.GoogleAPICallError` /
`google.auth.exceptions.GoogleAuthError`. `test_connection()` returns fixed messages keyed on the error class and
HTTP status code (not found, rejected credentials, unreachable). Logging records the exception class name and status
code only, never `str(exc)` or a traceback: `urllib3` connection errors embed the request URL, and an Azure request URL
carries the SAS token. This deliberately differs from the S3 adapter's `logger.exception`. `"azure"` is added to
`exception_sanitizer._CLIENT_MODULES` so operator-level errors from the Azure SDK are classified as client errors
(`"google"` is already there).

### D8. Wiring

| Place | Change |
|---|---|
| `sources/__init__.py` | import and export both adapters |
| `ingest_source.py` | add `azure_blob`, `gcs` to `ADAPTER_MANAGED_PROVIDERS`, `_get_provider_schemas()`, `_get_secret_fields_by_provider()` and the two description strings (`VALID_VALUES` derives from the set) |
| `secret_fields.py` | add `account_url` to `DESTINATION_FIELD_NAMES` |
| `constants.py` `LineageConstants` | `PROVIDER_AZURE_BLOB`, `PROVIDER_GCS` |
| `dataset_naming.py` | `_rules()` entry for `gcs` (`gs://{bucket}`, name from `prefix`); `_azure_blob_info()` and a dispatch branch for `azure_blob` |
| `data_card_run_builder.py` | `_LOCATION_RULES`: `azure_blob` -> `(("container",), ("prefix",))`, `gcs` -> `(("bucket",), ("prefix",))` |
| `exception_sanitizer.py` | add `"azure"` |
| docs | provider READMEs, `ingest_source_readme.md`, `OPERATORS.md`, `SECRETS_GUIDE.md` |

`_azure_blob_info()` takes the host from `account_url`, else from `AccountName=` (and `EndpointSuffix=`, default
`core.windows.net`) in the connection string, and never returns any other part of the connection string. A value
masked as a secret reference yields `unknown`.

No frontend, DTO, route or operator-registry change: `ingest_source` is already registered and the UI renders provider
forms from `get_metadata()`.

## Risks / Trade-offs

- [Azure SAS token or account key leaks through an SDK exception message] -> D7: no `str(exc)` or traceback in logs,
  fixed messages in `test_connection()`, a unit test that feeds an exception containing a SAS value and asserts it
  never reaches the log or the returned message.
- [Hierarchical-namespace (ADLS Gen2) accounts report directory markers as blobs] -> `hdi_isfolder` check plus
  `skip_empty_files`; documented in the Azure README.
- [Large containers with a selective `include_filter` still list every blob] -> unavoidable with both APIs; the lazy
  pager means the listing stops when `max_files` new documents are reached. Documented in the READMEs.
- [Blob modified in place with the same `last_modified` second] -> incremental skip uses `last_modified` only, as for
  S3. `etag` and `generation` are in the metadata for later use.
- [`service_account_json_path` reads a server-side file] -> same exposure as the existing Google Drive provider; the
  error text for a missing or unreadable file names the path but never file contents.
- [A SAS token or key from the vault paired with an attacker-chosen literal `account_url`] -> `account_url` is a
  destination field, so the resolver rejects a literal host outside `secrets.vault.allowed_destinations`. A literal
  `connection_string` carries its own key, so no vault secret is sent to it.
- [Pins drift] -> `azure-storage-blob` and `google-cloud-storage` stay pinned; PyPI has 3.18.2 for GCS, no bump is
  needed for this change.
