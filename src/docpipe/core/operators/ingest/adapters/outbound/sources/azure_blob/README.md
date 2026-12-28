# Azure Blob Storage Source Adapter

## Overview

The Azure Blob Storage source adapter ingests documents from an Azure Blob Storage container using the official `azure-storage-blob` SDK. Listing is metadata-only and lazily paged: binary content is downloaded on demand by downstream operators through `fetch_binary_content()`.

The adapter registers with `SourceAdapterFactory` under the provider name `azure_blob`.

## Features

- Explicit credential modes: connection string, account URL with account key, or account URL with SAS token (ambient identity / `DefaultAzureCredential` is never used)
- Lazy paged listing of blobs under a prefix (`recursive: true` or single-level `recursive: false`)
- Folder marker skipping (`/` suffix and ADLS Gen2 `hdi_isfolder` markers)
- File extension, size, hidden, empty, and glob exclude-pattern filtering
- Lazy binary retrieval by `azure_blob://<account>/<container>/<blob>`

## Configuration

### Credential Modes

Provide **exactly one** credential mode in `provider_config` together with `container`:

1. `connection_string`
2. `account_url` + `account_key`
3. `account_url` + `sas_token`

`connection_string` cannot be combined with `account_url`, `account_key`, or `sas_token`. `account_url` must start with `http://` or `https://` and must not carry a query string, fragment, or user information (pass a SAS token in `sas_token`).

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `container` | string | Yes | - | Azure Blob Storage container name |
| `connection_string` | string | Mode 1 | `None` | Storage account connection string |
| `account_url` | string | Modes 2–3 | `None` | Blob service endpoint URL (e.g. `https://<account>.blob.core.windows.net`) |
| `account_key` | string | Mode 2 | `None` | Storage account key |
| `sas_token` | string | Mode 3 | `None` | Shared access signature token |
| `prefix` | string | No | `""` | Key prefix to filter blobs (e.g. `documents/reports/`) |
| `recursive` | boolean | No | `true` | Whether to recursively traverse nested prefixes |
| `exclude_patterns` | list[string] | No | `[]` | Glob patterns excluded by file name or full path |
| `max_file_size_mb` | integer | No | `None` | Maximum file size in MB (`>= 1`). `None` means no limit |
| `skip_hidden_files` | boolean | No | `true` | Whether to skip blobs with any `.`-prefixed path segment |
| `skip_empty_files` | boolean | No | `true` | Whether to skip zero-byte blobs |

File extensions come from the operator-level `include_filter`, and the document limit from the operator-level `max_files`.

## Usage in Flow

```json
{
  "type": "ingest_source",
  "name": "ingest",
  "config": {
    "provider": "azure_blob",
    "provider_config": {
      "container": "my-documents",
      "account_url": "https://myaccount.blob.core.windows.net",
      "sas_token": "${AZURE_SAS_TOKEN}",
      "prefix": "documents/reports/",
      "recursive": true,
      "exclude_patterns": ["*.tmp", "~$*"],
      "max_file_size_mb": 100,
      "skip_hidden_files": true,
      "skip_empty_files": true
    },
    "include_filter": "pdf,docx",
    "max_files": 100
  }
}
```

## Notes

- **Non-recursive `prefix`:** When `recursive` is `false`, include a trailing slash on folder prefixes (for example, `"documents/"`); otherwise `walk_blobs` returns only the directory prefix itself.
- **ADLS Gen2 (Hierarchical Namespace):** Accounts with hierarchical namespace enabled are read through the Blob endpoint; directory placeholder blobs marked with `hdi_isfolder=true` are automatically skipped.
- **Large Containers with Selective `include_filter`:** Azure Blob Storage lists all blobs matching `prefix` on the server side; extension and exclude filters are applied client-side. Because the SDK pager is lazy, listing stops as soon as `max_files` newly processed documents are reached.
