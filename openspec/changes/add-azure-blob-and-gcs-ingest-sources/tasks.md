# Tasks

## 1. Shared object store module [backend]

- [x] 1.1 Add `sources/object_store_common.py` with `ObjectStoreSourceConfig` and `ObjectStoreFilter.should_skip()`; verify `tests/unit/operators/ingest/test_object_store_common.py` passes (parametrized: folder marker, empty, oversized, hidden, extension, exclude glob on name and on path, prefix and extension normalization)

## 2. Azure Blob provider [backend]

- [x] 2.1 Add `azure_blob/config.py` (`AzureBlobSourceConfig`: credential-mode validator, `account_url` rules, `SECRET_FIELDS`, `repr=False` and `sensitive` on credentials); verify `test_azure_blob_config.py` covers every credential scenario in the spec, including the SAS-in-URL rejection, and that `repr()` and `model_json_schema()` contain no credential value
- [x] 2.2 Add `azure_blob/adapter.py` and `__init__.py` (registered adapter: listing with `list_blobs` and `walk_blobs`, `hdi_isfolder` skip, lazy `Document`, `test_connection`, `build_config_from_operator_params`, `fetch_binary_content` with client cache and container/account check); verify `test_azure_blob_source_adapter.py` passes with the SDK mocked: prefix, non-recursive, folder marker, empty content, metadata fields, wrong container returns `None`, deleted blob returns `None`, `test_connection` success, not found and rejected credentials
- [x] 2.3 Verify an exception whose text contains a SAS token never reaches the log output or the `test_connection` message (caplog assertion in `test_azure_blob_source_adapter.py`)
- [x] 2.4 Write `azure_blob/README.md` following the Dropbox and S3 provider READMEs (credential modes, parameters, ADLS Gen2 note, large-container listing note); verify the example `provider_config` in it validates against `AzureBlobSourceConfig`

## 3. Google Cloud Storage provider [backend]

- [x] 3.1 Add `gcs/config.py` (`GcsSourceConfig`: exactly-one service account validator, JSON-object check, `SECRET_FIELDS`, `repr=False` and `sensitive`); verify `test_gcs_config.py` covers every credential scenario and that `repr()` and `model_json_schema()` contain no credential value
- [x] 3.2 Add `gcs/adapter.py` and `__init__.py` (listing with `delimiter` for non-recursive, folder placeholder skip, lazy `Document`, `test_connection`, `build_config_from_operator_params`, `fetch_binary_content` with client cache and bucket check); verify `test_gcs_source_adapter.py` passes with the SDK mocked, mirroring the scenarios in 2.2
- [x] 3.3 Write `gcs/README.md` (service account modes, parameters, listing note); verify its example `provider_config` validates against `GcsSourceConfig`

## 4. Operator, secrets, lineage and data card wiring [backend]

- [x] 4.1 Import and export both adapters in `sources/__init__.py`; add `azure_blob` and `gcs` to `ADAPTER_MANAGED_PROVIDERS`, `_get_provider_schemas()`, `_get_secret_fields_by_provider()` and both description strings in `ingest_source.py`; verify `SourceAdapterFactory.is_registered()` is true for both and `IngestSourceOperator.get_metadata()` lists them in `provider` valid values, `provider_config` schemas and `secret_fields_by_provider` (extend `test_ingest_source_metadata.py` and `test_source_adapter_factory.py`)
- [x] 4.2 Add `account_url` to `DESTINATION_FIELD_NAMES` in `core/operators/secret_fields.py`; verify a resolver test shows a node with a vault `account_key` and a literal `account_url` outside `allowed_destinations` fails with `VAULT_DESTINATION_NOT_PERMITTED`, and passes when the host is allowed
- [x] 4.3 Add `PROVIDER_AZURE_BLOB` and `PROVIDER_GCS` to `LineageConstants`, the `gcs` rule and `_azure_blob_info()` to `dataset_naming.py`; verify the lineage naming tests cover the spec scenarios (GCS bucket and prefix, Azure from `account_url`, from connection string `AccountName`, and `unknown` for a masked reference) and that no connection string part other than the account host is returned
- [x] 4.4 Add `azure_blob` and `gcs` to `DataCardRunBuilder._LOCATION_RULES`; verify the data card builder tests show container or bucket as the name and prefix as the path
- [x] 4.5 Add `"azure"` to `_CLIENT_MODULES` in `exception_sanitizer.py`; verify a test classifies an `azure.core.exceptions.AzureError` as `CATEGORY_CLIENT`
- [x] 4.6 Verify end-to-end through the operator with a mocked adapter SDK: an `ingest_source` node with `provider: gcs` and one with `provider: azure_blob` produce documents, skip an unchanged document on the second run with reason `"Document already processed"`, and stop at `max_files` (add to `test_ingest_source.py` or a new `test_ingest_source_object_stores.py`)

## 5. Documentation [backend]

- [x] 5.1 Update `docs/operators/ingest/ingest_source_readme.md` and `docs/reference/OPERATORS.md` with the two providers, their parameters and one example each; verify the examples are accepted by `docling-pipelines --flow-file <flow> --validate` after substituting dummy values
- [x] 5.2 Update `docs/guides/SECRETS_GUIDE.md` provider table (`azure_blob`, `gcs` secret-capable fields) and the destination-field list (`account_url`); verify the table matches `secret_fields_by_provider` output
- [x] 5.3 Link both provider READMEs from the ingest operator README; verify every relative link resolves

## 6. Final verification [backend]

- [x] 6.1 Run `source .venv/bin/activate && pytest tests/unit/operators/ingest tests/unit/core tests/unit/utils -v` and verify all pass, including the existing S3, Dropbox and Google Drive tests
- [x] 6.2 Run `ruff check` on every changed Python file and `pre-commit run --from-ref origin/main --to-ref HEAD`; verify both pass, including `detect-secrets` on the example credentials
- [x] 6.3 Run `openspec validate add-azure-blob-and-gcs-ingest-sources --strict`; verify it passes
