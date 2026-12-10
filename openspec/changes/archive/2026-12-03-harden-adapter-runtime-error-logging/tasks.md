# Tasks

## 1. Google Drive lazy binary fetch

- [x] 1.1 [backend] Add regression cases in `tests/unit/operators/ingest/test_google_drive_source_adapter.py` using the real `fetch_binary_content()` and a fake SDK boundary. Exercise an unclassified exception during service setup and a chained exception during metadata lookup or download, with unregistered synthetic values. Verify that the old path leaks the values; after the fix, verify the provider/operation diagnostic, no value or traceback in fully formatted log output, and the `None` fallback.
- [x] 1.2 [backend] Isolate direct `GoogleDriveSourceConfig` validation from SDK work and use a fixed diagnostic with no traceback for runtime failures. Run the Google Drive adapter tests, including rejected configuration, unsupported exports, and successful downloads.

## 2. SharePoint ACL token acquisition

- [x] 2.1 [backend] Add regression cases in `tests/unit/operators/acl/test_sharepoint_adapter_graph.py` for synthetic text in both OAuth error fields, malformed token responses, and an SDK exception with a chained cause. Use the real adapter and replace only MSAL or Graph calls. Verify the error type, status and code, and the absence of synthetic values from formatted exception chains and downstream logs (permission retrieval and connection check).
- [x] 2.2 [backend] Normalize rejected results and SDK exceptions at token acquisition without chaining the original SDK failure. Run the SharePoint adapter tests and verify successful token caching, missing-dependency guidance, existing failure fallbacks, and no cache entry on failed acquisition.

## 3. Verify integration

- [x] 3.1 [backend] Run the Google Drive and SharePoint adapter tests plus the ACL operator-path tests, with no live credentials or network calls. Run Ruff lint and formatting checks and mypy on the touched Python files, and run `openspec validate harden-adapter-runtime-error-logging --strict`.
