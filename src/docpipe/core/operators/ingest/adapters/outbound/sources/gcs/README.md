# Google Cloud Storage Source Adapter

## Overview

The Google Cloud Storage (GCS) source adapter ingests documents from a GCS bucket using the official `google-cloud-storage` SDK. Listing is metadata-only and lazily paged: binary content is downloaded on demand by downstream operators through `fetch_binary_content()`.

The adapter registers with `SourceAdapterFactory` under the provider name `gcs`.

## Features

- Explicit service account credentials: inline `service_account_json` or `service_account_json_path` (Application Default Credentials are never used)
- Lazy paged listing of objects under a prefix (`recursive: true` or single-level `recursive: false`)
- Folder placeholder object skipping (`/` suffix)
- File extension, size, hidden, empty, and glob exclude-pattern filtering
- Lazy binary retrieval by `gs://<bucket>/<object>`

## Configuration

### Credential Modes

Provide **exactly one** service account mode in `provider_config` together with `bucket`:

1. `service_account_json` (inline JSON object or JSON string)
2. `service_account_json_path` (path to a service account key file)

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `bucket` | string | Yes | - | Google Cloud Storage bucket name |
| `service_account_json` | object \| string | Mode 1 | `None` | Inline service account key as a JSON object or JSON string |
| `service_account_json_path` | string | Mode 2 | `None` | Path to a service account key file |
| `project_id` | string | No | `None` | Google Cloud project ID; defaults to the project in the service account key |
| `prefix` | string | No | `""` | Key prefix to filter objects (e.g. `documents/reports/`) |
| `recursive` | boolean | No | `true` | Whether to recursively traverse nested prefixes |
| `exclude_patterns` | list[string] | No | `[]` | Glob patterns excluded by file name or full path |
| `max_file_size_mb` | integer | No | `None` | Maximum file size in MB (`>= 1`). `None` means no limit |
| `skip_hidden_files` | boolean | No | `true` | Whether to skip objects with any `.`-prefixed path segment |
| `skip_empty_files` | boolean | No | `true` | Whether to skip zero-byte objects |

File extensions come from the operator-level `include_filter`, and the document limit from the operator-level `max_files`.

## Usage in Flow

```json
{
  "type": "ingest_source",
  "name": "ingest",
  "config": {
    "provider": "gcs",
    "provider_config": {
      "bucket": "my-documents",
      "service_account_json_path": "/secrets/gcs-reader.json",
      "project_id": "my-project",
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

- **Large Buckets with Selective `include_filter`:** GCS lists all objects matching `prefix` on the server side; extension and exclude filters are applied client-side. Because the SDK pager is lazy, listing stops as soon as `max_files` newly processed documents are reached.
