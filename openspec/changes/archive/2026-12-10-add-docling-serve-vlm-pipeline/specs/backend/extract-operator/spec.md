# backend/extract-operator Specification

## Purpose

The `backend/extract-operator` capability defines the behavioral contracts for `ExtractOperator` document text extraction across `docling_library` and `docling_serve` providers, including Vision-Language Model (VLM) pipeline configuration, remote VLM API forwarding, and thread-safe converter caching.

## ADDED Requirements

### Requirement: ExtractOperator PyArrow table and metadata contract
`ExtractOperator.transform(table)` SHALL accept a PyArrow `Table` containing document rows with binary content or source references, emit a PyArrow `Table` containing the configured primary `doc_column` and any requested `additional_formats` columns, and return `(tables, metadata)` with `total_docs_count`, `processed_docs_count`, and per-document failure/skip records.

#### Scenario: Successful extraction returns populated doc_column and metadata
- **WHEN** `ExtractOperator.transform(table)` processes a valid document row using `docling_serve` or `docling_library`
- **THEN** the output `pa.Table` contains the extracted text in `doc_column` (and any requested `additional_formats` columns) and `metadata` records `total_docs_count` and `processed_docs_count`

#### Scenario: Failed document extraction is recorded in metadata
- **WHEN** extraction fails for a document row
- **THEN** `ExtractOperator.transform(table)` records the failure in `metadata` via `record_failed_document()` with `doc_id`, `doc_name`, and `reason`

### Requirement: Docling Serve VLM preset pipeline configuration
When `text_extraction.provider` is `"docling_serve"` and `provider_config.vlm_pipeline` specifies a `preset` without a per-request remote `api` block, the operator SHALL submit `pipeline="vlm"` and `vlm_pipeline_preset=<preset>` to the Docling Serve conversion endpoint and SHALL omit standard OCR parameters.

#### Scenario: Preset-only VLM request forwards chandra_ocr2 preset
- **WHEN** `provider_config.vlm_pipeline` is configured with `{"preset": "chandra_ocr2"}`
- **THEN** the submitted Docling Serve request options include `pipeline="vlm"` and `vlm_pipeline_preset="chandra_ocr2"`, and omit `do_ocr`, `ocr_preset`, `ocr_mode`, and `ocr_languages`

#### Scenario: Empty vlm_pipeline object enables VLM with default preset
- **WHEN** `provider_config.vlm_pipeline` is configured as `{}`
- **THEN** the submitted Docling Serve request options include `pipeline="vlm"` and `vlm_pipeline_preset="granite_docling"`

### Requirement: Docling Serve per-request remote VLM API configuration
When `provider_config.vlm_pipeline.api` is provided for `docling_serve`, the operator SHALL enable remote services (`enable_remote_services=True`), set `pipeline="vlm"`, omit `vlm_pipeline_preset`, and forward `vlm_pipeline_model_api` (`url`, `params`, `headers`, `timeout`, `response_format`, and optional `prompt`/`concurrency`) as a JSON string in multipart/form-data, defaulting `response_format` to `"chandra_html"` for `chandra_ocr2` or `"markdown"` otherwise.

#### Scenario: Remote VLM pod URL and model are forwarded as JSON in multipart form-data
- **WHEN** `vlm_pipeline` is configured with `preset="chandra_ocr2"` and `api={"url": "http://chandra-vllm:8000", "model": "datalab-to/chandra-ocr-2", "api_key": "secret", "timeout": 300}` <!-- pragma: allowlist secret -->
- **THEN** the multipart form-data includes `pipeline="vlm"`, `enable_remote_services=True`, and `vlm_pipeline_model_api` (without `vlm_pipeline_preset`, which `docling-serve` forbids mixing) serialized as a JSON string with `url="http://chandra-vllm:8000/v1/chat/completions"`, `params={"model": "datalab-to/chandra-ocr-2"}`, `headers={"Authorization": "Bearer secret"}`, `response_format="chandra_html"`, and `timeout=300`

#### Scenario: Default response_format falls back to markdown for non-Chandra presets
- **WHEN** `vlm_pipeline` is configured with `preset="granite_docling"` and `api={"url": "http://vllm:8000"}` without `response_format`
- **THEN** `vlm_pipeline_model_api["response_format"]` defaults to `"markdown"`

#### Scenario: Existing /v1/chat/completions suffix is not duplicated
- **WHEN** `vlm_pipeline.api.url` already ends with `/v1/chat/completions`
- **THEN** `vlm_pipeline_model_api["url"]` preserves the URL without appending a duplicate `/v1/chat/completions` suffix

#### Scenario: Explicit params and headers are preserved alongside convenience fields
- **WHEN** `vlm_pipeline.api` provides `params={"model": "custom", "max_tokens": 12384}` and `headers={"X-Custom": "1"}`
- **THEN** `vlm_pipeline_model_api` preserves those keys without overwriting explicit `Authorization` or `model` values

### Requirement: Docling Serve VLM configuration validation and metadata exposure
`DoclingServeConfig` SHALL expose `vlm_pipeline` in `GET /api/v1/operators/metadata` and `POST /api/v1/validation/validate_flow`, rejecting invalid `vlm_pipeline` types, non-dict `api` blocks, or `api` blocks missing a non-empty `url`.

#### Scenario: Metadata endpoint exposes vlm_pipeline schema for docling_serve
- **WHEN** `GET /api/v1/operators/metadata` is called
- **THEN** the `extract_operator` metadata includes the `docling_serve` `vlm_pipeline` schema fields (`preset`, `api`)

#### Scenario: Missing url in vlm_pipeline.api fails validation
- **WHEN** `vlm_pipeline.api` is provided without a non-empty `url`
- **THEN** config validation fails with a descriptive `ValueError`

### Requirement: Docling Library OpenAI VLM engine uses standard model parameter
When `text_extraction.provider` is `"docling_library"` with `vlm_pipeline.engine="api_openai"`, the provider SHALL pass `"model"` (not `"model_name"`) in `ApiVlmEngineOptions.params`.

#### Scenario: OpenAI-compatible VLM request sends model key
- **WHEN** `vlm_pipeline` is configured with `engine="api_openai"`, `api_key="test-key"`, `model_id="datalab-to/chandra-ocr-2"`, and `api_base="http://localhost:8000"` <!-- pragma: allowlist secret -->
- **THEN** `ApiVlmEngineOptions.params` contains `"model": "datalab-to/chandra-ocr-2"` and does not use `"model_name"`

### Requirement: Thread-local DocumentConverter cache isolates distinct pipeline configurations
`_converter_cache_key()` SHALL compute a cache key that incorporates both the format option class (`pipeline_cls`) and serialized `pipeline_options` for each `InputFormat`, ensuring distinct VLM presets, VLM engines, and standard/OCR pipelines never share a cached `DocumentConverter`.

#### Scenario: Different VLM presets produce distinct converter cache keys
- **WHEN** `_converter_cache_key()` is called for `chandra_ocr2` and for `granite_docling`
- **THEN** the returned cache keys are different

#### Scenario: VLM pipeline and standard PDF pipeline produce distinct cache keys
- **WHEN** `_converter_cache_key()` is called for a `VlmPipeline` `PdfFormatOption` and a `StandardPdfPipeline` `PdfFormatOption`
- **THEN** the returned cache keys are different

#### Scenario: Identical pipeline configurations produce identical cache keys
- **WHEN** `_converter_cache_key()` is called twice with equivalent `format_options`
- **THEN** the returned cache keys are identical
