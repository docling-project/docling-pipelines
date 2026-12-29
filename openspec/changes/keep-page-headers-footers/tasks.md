# Tasks

## 1. Page headers and footers

- [x] 1.1 [backend] Add `keep_page_headers_footers` to `DoclingLibraryConfig` and `DoclingServeConfig`, and pass it through `TextExtractionAdapterFactory.build_adapter_config`; verify with `pytest tests/unit/operators/extract/adapters/outbound/text_extraction/test_text_extraction_adapter_factory.py`.
- [x] 1.2 [backend] Apply the setting in `OperatorUtils.extract_content` before the export and log the number of lines that are left out; verify with `pytest tests/unit/util/test_operator_utils.py -k page_headers_footers`.
- [x] 1.3 [backend] In `DoclingServeAdapter`, request JSON when the setting is on and export the content from it, for v1 and v2 responses; verify with `pytest tests/unit/operators/extract/adapters/outbound/text_extraction/test_docling_serve_adapter.py -k page_headers_footers`.

## 2. Documentation and checks

- [x] 2.1 [backend] Document the setting in the operator readme and in `docs/reference/OPERATORS.md`.
- [x] 2.2 [backend] Compare extraction and search before and after on one-page invoices and on long contracts, and write the result into the pull request.
